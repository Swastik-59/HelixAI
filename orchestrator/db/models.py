# orchestrator/db/models.py
from sqlalchemy import (
    Column, String, DateTime, ForeignKey, Text, Enum as SQLEnum,
    Integer, Table, JSON, Index
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import uuid
import enum
from typing import Any, Dict

Base = declarative_base()


class WorkflowStatus(str, enum.Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class TaskStatus(str, enum.Enum):
    PENDING = "PENDING"      # Ready to be queued (or waiting for deps)
    WAITING = "WAITING"      # Waiting for dependencies (legacy support)
    QUEUED = "QUEUED"        # In Redis stream, waiting for a worker
    RUNNING = "RUNNING"      # Picked up by a worker
    COMPLETED = "COMPLETED"  # Successfully finished
    FAILED = "FAILED"        # Failed execution
    RETRYING = "RETRYING"
    ORPHANED = "ORPHANED"


class WorkerStatus(str, enum.Enum):
    IDLE = "IDLE"
    BUSY = "BUSY"
    DEAD = "DEAD"


class ChatStatus(str, enum.Enum):
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    STREAMING = "STREAMING"


class Workflow(Base):
    __tablename__ = "workflows"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    status = Column(SQLEnum(WorkflowStatus), default=WorkflowStatus.PENDING, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # FIXED NAME — avoid "metadata"
    workflow_metadata = Column(JSON, default=dict)

    tasks = relationship("Task", back_populates="workflow", cascade="all, delete-orphan")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "status": self.status.value,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "metadata": self.workflow_metadata or {},
        }


class Task(Base):
    __tablename__ = "tasks"
    
    # Add indexes for frequently queried columns
    __table_args__ = (
        Index('ix_tasks_status', 'status'),
        Index('ix_tasks_workflow_id', 'workflow_id'),
        Index('ix_tasks_status_workflow', 'status', 'workflow_id'),
        Index('ix_tasks_required_capability', 'required_capability'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id = Column(UUID(as_uuid=True), ForeignKey("workflows.id"), nullable=False)
    task_type = Column(String(50), nullable=False)
    required_capability = Column(String(50), nullable=True)
    status = Column(SQLEnum(TaskStatus), default=TaskStatus.PENDING, nullable=False)

    input_data = Column(JSON, nullable=False, default=dict)
    output_data = Column(JSON, default=dict)
    result = Column(JSON, default=dict)

    error = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)
    step_number = Column(Integer, nullable=True)

    assigned_worker_id = Column(UUID(as_uuid=True), nullable=True)
    assigned_at = Column(DateTime(timezone=True), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    workflow = relationship("Workflow", back_populates="tasks")

    parents = relationship(
        "TaskDependency",
        foreign_keys="TaskDependency.child_id",
        back_populates="child",
        cascade="all, delete-orphan"
    )
    children = relationship(
        "TaskDependency",
        foreign_keys="TaskDependency.parent_id",
        back_populates="parent",
        cascade="all, delete-orphan"
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "workflow_id": str(self.workflow_id),
            "task_type": self.task_type,
            "required_capability": self.required_capability,
            "status": self.status.value,
            "input_data": self.input_data,
            "output_data": self.output_data,
            "result": self.result,
            "error": self.error,
            "retry_count": self.retry_count,
            "step_number": self.step_number,
            "assigned_worker_id": str(self.assigned_worker_id) if self.assigned_worker_id else None,
            "assigned_at": self.assigned_at.isoformat() if self.assigned_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class TaskDependency(Base):
    __tablename__ = "task_dependencies"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    parent_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False)
    child_id = Column(UUID(as_uuid=True), ForeignKey("tasks.id"), nullable=False)

    parent = relationship("Task", foreign_keys=[parent_id], back_populates="children")
    child = relationship("Task", foreign_keys=[child_id], back_populates="parents")

class Worker(Base):
    __tablename__ = "workers"
    
    # Add indexes for frequently queried columns
    __table_args__ = (
        Index('ix_workers_status', 'status'),
        Index('ix_workers_last_heartbeat', 'last_heartbeat'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    worker_id = Column(String(255), unique=True, nullable=False)
    worker_type = Column(String(50), nullable=False)

    status = Column(SQLEnum(WorkerStatus), default=WorkerStatus.IDLE, nullable=False)

    capabilities = Column(JSON, default={})

    current_task_id = Column(UUID(as_uuid=True), nullable=True)
    last_heartbeat = Column(DateTime(timezone=True), nullable=True)
    registered_at = Column(DateTime(timezone=True), server_default=func.now())

    total_tasks_completed = Column(Integer, default=0)
    total_tasks_failed = Column(Integer, default=0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "worker_id": self.worker_id,
            "worker_type": self.worker_type,
            "status": self.status.value,
            "capabilities": self.capabilities or {},
            "current_task_id": str(self.current_task_id) if self.current_task_id else None,
            "last_heartbeat": self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            "registered_at": self.registered_at.isoformat() if self.registered_at else None,
            "total_tasks_completed": self.total_tasks_completed,
            "total_tasks_failed": self.total_tasks_failed,
        }


class Chat(Base):
    """
    Chat model - represents a user conversation.
    Users interact with HelixAI through chat messages only.
    Each chat message triggers automatic workflow creation behind the scenes.
    """
    __tablename__ = "chats"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # User input
    user_message = Column(Text, nullable=False)
    attachments = Column(JSON, default=list)  # List of file paths/URLs
    
    # Intent classification results
    intent_type = Column(String(50), nullable=True)
    intent_confidence = Column(Integer, default=0)
    
    # Associated workflow (hidden from user)
    workflow_id = Column(UUID(as_uuid=True), ForeignKey("workflows.id"), nullable=True)
    
    # Chat status and response
    status = Column(SQLEnum(ChatStatus), default=ChatStatus.PROCESSING, nullable=False)
    response = Column(Text, nullable=True)  # Final response to user
    error = Column(Text, nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    
    # Relationship to workflow
    workflow = relationship("Workflow", backref="chat")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "user_message": self.user_message,
            "attachments": self.attachments or [],
            "intent_type": self.intent_type,
            "status": self.status.value,
            "response": self.response,
            "error": self.error,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            # Note: workflow_id is intentionally NOT exposed to users
        }


class ChatSession(Base):
    """
    ChatSession model - represents a full conversation thread.
    Stores multiple messages in a single session (like ChatGPT conversations).
    """
    __tablename__ = "chat_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Session title (auto-generated from first message)
    title = Column(String(255), nullable=False)
    
    # All messages in the session as JSON array
    # Format: [{"id": "...", "role": "user|assistant|system", "content": "...", "timestamp": "..."}]
    messages = Column(JSON, default=list)
    
    # Session metadata
    last_message_preview = Column(String(255), nullable=True)
    message_count = Column(Integer, default=0)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "title": self.title,
            "messages": self.messages or [],
            "last_message_preview": self.last_message_preview,
            "message_count": self.message_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class FeedbackType(str, enum.Enum):
    THUMBS_UP = "thumbs_up"
    THUMBS_DOWN = "thumbs_down"


class CheckpointReason(str, enum.Enum):
    """Reason for creating a checkpoint"""
    MANUAL = "manual"           # User requested
    AUTO_PERIODIC = "periodic"  # Auto-save interval
    BEFORE_TOOL = "before_tool" # Before dangerous tool execution
    TASK_COMPLETE = "task_complete"  # After task completion
    FAILURE = "failure"         # On task failure


class WorkflowCheckpoint(Base):
    """
    Checkpoint for workflow state - enables pause/resume and failure recovery.
    Stores complete workflow state at a point in time.
    """
    __tablename__ = "workflow_checkpoints"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id = Column(UUID(as_uuid=True), ForeignKey("workflows.id"), nullable=False)
    
    # Checkpoint metadata
    reason = Column(SQLEnum(CheckpointReason), nullable=False)
    description = Column(String(255), nullable=True)
    
    # Snapshot of workflow state
    workflow_status = Column(SQLEnum(WorkflowStatus), nullable=False)
    workflow_metadata = Column(JSON, default=dict)
    
    # Snapshot of all tasks at checkpoint time
    # Format: [{"task_id": "...", "status": "...", "input_data": {...}, "output_data": {...}}]
    tasks_snapshot = Column(JSON, default=list)
    
    # Resume data for restoring state
    resume_data = Column(JSON, default=dict)  # Additional state needed for resumption
    
    # Last completed step (for resume from point)
    last_completed_step = Column(Integer, nullable=True)
    
    # Resume tracking
    can_resume = Column(Integer, default=1)  # Boolean: can this checkpoint be resumed
    resumed_from = Column(UUID(as_uuid=True), ForeignKey("workflow_checkpoints.id"), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    # Relationship
    workflow = relationship("Workflow", backref="checkpoints")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "workflow_id": str(self.workflow_id),
            "reason": self.reason.value,
            "description": self.description,
            "workflow_status": self.workflow_status.value,
            "workflow_metadata": self.workflow_metadata,
            "tasks_snapshot": self.tasks_snapshot,
            "last_completed_step": self.last_completed_step,
            "resume_data": self.resume_data or {},
            "can_resume": bool(self.can_resume),
            "resumed_from": str(self.resumed_from) if self.resumed_from else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Document(Base):
    """
    Document model - represents uploaded documents for RAG.
    Persists document metadata so uploads survive restarts.
    """
    __tablename__ = "documents"
    
    __table_args__ = (
        Index('ix_documents_collection', 'collection'),
        Index('ix_documents_created_at', 'created_at'),
    )

    id = Column(String(255), primary_key=True)  # MD5 hash
    filename = Column(String(500), nullable=False)
    collection = Column(String(100), default="default", nullable=False)
    
    # File metadata
    content_type = Column(String(100), nullable=True)
    size = Column(Integer, nullable=False)
    file_path = Column(String(1000), nullable=True)  # Path on disk
    
    # Content and chunking
    content = Column(Text, nullable=True)  # Full text content
    chunks_count = Column(Integer, default=0)
    
    # Qdrant storage status
    stored_in_qdrant = Column(Integer, default=0)  # Boolean: 1 if stored, 0 if not
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "filename": self.filename,
            "collection": self.collection,
            "content_type": self.content_type,
            "size": self.size,
            "chunks_count": self.chunks_count,
            "stored_in_qdrant": bool(self.stored_in_qdrant),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "uploaded_at": self.created_at.isoformat() if self.created_at else None,
        }


class Image(Base):
    """
    Image model - represents uploaded images for vision analysis.
    Stores image metadata and file paths for multimodal LLM processing.
    """
    __tablename__ = "images"
    
    __table_args__ = (
        Index('ix_images_created_at', 'created_at'),
    )

    id = Column(String(255), primary_key=True)  # MD5 hash
    filename = Column(String(500), nullable=False)
    
    # File metadata
    path = Column(String(1000), nullable=False)  # Path on disk
    content_type = Column(String(100), nullable=False)
    size = Column(Integer, nullable=False)  # Size in bytes
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "filename": self.filename,
            "path": self.path,
            "content_type": self.content_type,
            "size": self.size,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class WorkflowTemplate(Base):
    """
    Workflow template - reusable workflow configurations.
    Allows users to save and reuse workflow patterns.
    """
    __tablename__ = "workflow_templates"
    
    __table_args__ = (
        Index('ix_templates_created_at', 'created_at'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    
    # Template configuration
    steps_json = Column(JSON, nullable=False)  # List of step definitions
    input_schema = Column(JSON, nullable=True)  # Expected input parameters
    
    # Metadata
    category = Column(String(100), nullable=True)  # e.g., "code", "research", "analysis"
    tags = Column(JSON, default=list)  # Searchable tags
    
    # Usage tracking
    use_count = Column(Integer, default=0)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "description": self.description,
            "steps": self.steps_json,
            "input_schema": self.input_schema,
            "category": self.category,
            "tags": self.tags or [],
            "use_count": self.use_count,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class AudioRecording(Base):
    """
    Audio recording model - represents uploaded or synthesized audio files.
    Stores audio metadata for STT transcription and TTS synthesis.
    """
    __tablename__ = "audio_recordings"
    
    __table_args__ = (
        Index('ix_audio_created_at', 'created_at'),
    )

    id = Column(String(255), primary_key=True)  # MD5 hash
    filename = Column(String(500), nullable=False)
    
    # File metadata
    path = Column(String(1000), nullable=False)  # Path on disk
    content_type = Column(String(100), nullable=True)
    size = Column(Integer, nullable=False)  # Size in bytes
    duration = Column(Integer, default=0)  # Duration in seconds (float stored as int * 100)
    
    # Transcription/synthesis data
    transcription = Column(Text, nullable=True)  # STT result
    language = Column(String(10), nullable=True)  # Detected/specified language
    is_synthesized = Column(Integer, default=0)  # 1 if TTS-generated, 0 if uploaded
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "filename": self.filename,
            "path": self.path,
            "content_type": self.content_type,
            "size": self.size,
            "duration": self.duration / 100.0 if self.duration else 0.0,
            "transcription": self.transcription,
            "language": self.language,
            "is_synthesized": bool(self.is_synthesized),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Feedback(Base):
    """
    User feedback on responses - used for learning and improvement.
    """
    __tablename__ = "feedback"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # What the feedback is about
    message_id = Column(String(100), nullable=False)  # ID of the assistant message
    session_id = Column(UUID(as_uuid=True), nullable=True)  # Optional session reference
    workflow_id = Column(UUID(as_uuid=True), nullable=True)  # Optional workflow reference
    
    # The feedback itself
    feedback_type = Column(SQLEnum(FeedbackType), nullable=False)
    comment = Column(Text, nullable=True)  # Optional user comment
    
    # Context for learning
    user_message = Column(Text, nullable=True)  # The prompt that led to this response
    assistant_response = Column(Text, nullable=True)  # The response that was rated
    tools_used = Column(JSON, default=list)  # List of tools used in this response
    
    # Metadata
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "message_id": self.message_id,
            "session_id": str(self.session_id) if self.session_id else None,
            "feedback_type": self.feedback_type.value,
            "comment": self.comment,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }

class DiscussionMode(str, enum.Enum):
    """Multi-model discussion modes"""
    DEBATE = "debate"
    CONSENSUS = "consensus"
    REVIEW = "review"
    ROUND_ROBIN = "round_robin"
    EXPERT_PANEL = "expert_panel"


class DiscussionStatus(str, enum.Enum):
    """Discussion execution status"""
    INITIALIZING = "initializing"
    RUNNING = "running"
    STOPPED = "stopped"
    COMPLETED = "completed"
    FAILED = "failed"


class DiscussionSession(Base):
    """
    Persisted multi-model discussion session.
    Stores discussion transcripts, participants, and final synthesis.
    """
    __tablename__ = "discussion_sessions"
    
    __table_args__ = (
        Index('ix_discussions_created_at', 'created_at'),
        Index('ix_discussions_status', 'status'),
        Index('ix_discussions_chat_session_id', 'chat_session_id'),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # The query/topic being discussed
    query = Column(Text, nullable=False)
    
    # Discussion configuration
    mode = Column(SQLEnum(DiscussionMode), nullable=False, default=DiscussionMode.CONSENSUS)
    max_turns = Column(Integer, default=3)
    
    # Participating models (stored as JSON array)
    # Format: [{"model": "...", "name": "...", "role": "..."}]
    participating_models = Column(JSON, default=list)
    
    # Discussion turns (full transcript)
    # Format: [{"turn_number": 1, "responses": [{...}], "summary": "...", "consensus_reached": false}]
    turns = Column(JSON, default=list)
    
    # Final synthesis/answer
    final_answer = Column(Text, nullable=True)
    confidence_scores = Column(JSON, default=dict)  # {model_id: score}
    
    # Status tracking
    status = Column(SQLEnum(DiscussionStatus), default=DiscussionStatus.INITIALIZING, nullable=False)
    
    # Optional link to chat session
    chat_session_id = Column(UUID(as_uuid=True), ForeignKey("chat_sessions.id"), nullable=True)
    
    # Session metadata (renamed from 'metadata' to avoid SQLAlchemy conflict)
    session_metadata = Column(JSON, default=dict)  # Extra info like conversation_history
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)
    
    # Relationship to chat session
    chat_session = relationship("ChatSession", backref="discussions")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": str(self.id),
            "query": self.query,
            "mode": self.mode.value,
            "max_turns": self.max_turns,
            "participating_models": self.participating_models or [],
            "turns": self.turns or [],
            "final_answer": self.final_answer,
            "confidence_scores": self.confidence_scores or {},
            "status": self.status.value,
            "chat_session_id": str(self.chat_session_id) if self.chat_session_id else None,
            "metadata": self.session_metadata or {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
        }