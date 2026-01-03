"""
Multi-Model Discussion System

Enables multiple LLMs to discuss, debate, and synthesize answers collaboratively.
Supports various discussion modes:
- Debate: Models argue different perspectives
- Consensus: Models work together to find common ground  
- Review: One model generates, others critique and improve
- Round Robin: Each model builds on the previous response

All discussions stream real-time updates to the UI via Redis pub/sub.
"""

import asyncio
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

import httpx
import redis.asyncio as aioredis

from workers.llm_worker.llm_client import MultiModelConfig, get_multi_model_config

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")


class DiscussionMode(str, Enum):
    """How models interact during discussion"""
    DEBATE = "debate"           # Models argue different perspectives
    CONSENSUS = "consensus"     # Models build toward agreement
    REVIEW = "review"           # Generate → critique → improve cycle
    ROUND_ROBIN = "round_robin" # Each model adds to the discussion
    EXPERT_PANEL = "expert_panel"  # Specialists provide domain expertise


class DiscussionPhase(str, Enum):
    """Current phase of the discussion"""
    INITIALIZING = "initializing"
    GENERATING = "generating"
    CRITIQUING = "critiquing"
    SYNTHESIZING = "synthesizing"
    VOTING = "voting"
    COMPLETE = "complete"


@dataclass
class ModelResponse:
    """A single model's contribution to the discussion"""
    model_id: str
    model_name: str
    role: str  # e.g., "advocate", "critic", "synthesizer"
    content: str
    reasoning: Optional[str] = None
    confidence: float = 0.8
    timestamp: datetime = field(default_factory=datetime.utcnow)
    tokens_used: int = 0
    phase: DiscussionPhase = DiscussionPhase.GENERATING
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_name": self.model_name,
            "role": self.role,
            "content": self.content,
            "reasoning": self.reasoning,
            "confidence": self.confidence,
            "timestamp": self.timestamp.isoformat(),
            "tokens_used": self.tokens_used,
            "phase": self.phase.value,
        }


@dataclass 
class DiscussionTurn:
    """A complete turn in the discussion (all models respond)"""
    turn_number: int
    responses: List[ModelResponse] = field(default_factory=list)
    summary: Optional[str] = None
    consensus_reached: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "turn_number": self.turn_number,
            "responses": [r.to_dict() for r in self.responses],
            "summary": self.summary,
            "consensus_reached": self.consensus_reached,
        }


@dataclass
class Discussion:
    """Complete multi-model discussion session"""
    discussion_id: str
    query: str
    mode: DiscussionMode
    participating_models: List[Dict[str, str]]  # [{model, name, role}]
    turns: List[DiscussionTurn] = field(default_factory=list)
    final_answer: Optional[str] = None
    confidence_scores: Dict[str, float] = field(default_factory=dict)
    phase: DiscussionPhase = DiscussionPhase.INITIALIZING
    started_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: Optional[datetime] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "discussion_id": self.discussion_id,
            "query": self.query,
            "mode": self.mode.value,
            "participating_models": self.participating_models,
            "turns": [t.to_dict() for t in self.turns],
            "final_answer": self.final_answer,
            "confidence_scores": self.confidence_scores,
            "phase": self.phase.value,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "metadata": self.metadata,
        }


# Database imports for persistence
from orchestrator.db.database import AsyncSessionLocal
from orchestrator.db.models import (
    DiscussionSession as DiscussionSessionModel,
    DiscussionMode as DiscussionModeEnum,
    DiscussionStatus as DiscussionStatusEnum,
)


class MultiModelDiscussionService:
    """
    Orchestrates discussions between multiple LLM models.
    
    Streams real-time updates via Redis pub/sub so the UI can show
    the conversation as it happens.
    
    Now with database persistence for discussion history.
    """
    
    def __init__(self):
        self.multi_config = get_multi_model_config()
        self.redis_client: Optional[aioredis.Redis] = None
        self.active_discussions: Dict[str, Discussion] = {}
        self.stopped_discussions: set = set()  # Track stopped discussions
        
    async def get_redis(self) -> aioredis.Redis:
        """Get or create Redis connection"""
        if not self.redis_client:
            self.redis_client = await aioredis.from_url(
                REDIS_URL,
                encoding="utf-8",
                decode_responses=True
            )
        return self.redis_client
    
    async def publish_update(self, discussion_id: str, event_type: str, data: Dict[str, Any]):
        """Publish discussion update to Redis for real-time UI streaming"""
        redis = await self.get_redis()
        channel = f"discussion:{discussion_id}"
        message = {
            "type": event_type,
            "timestamp": datetime.utcnow().isoformat(),
            **data
        }
        await redis.publish(channel, json.dumps(message))

    async def persist_discussion(self, discussion: Discussion, status: str = "running"):
        """Persist discussion state to database"""
        try:
            async with AsyncSessionLocal() as session:
                # Try to find existing record
                from sqlalchemy import select
                result = await session.execute(
                    select(DiscussionSessionModel).where(
                        DiscussionSessionModel.id == uuid.UUID(discussion.discussion_id)
                    )
                )
                db_discussion = result.scalar_one_or_none()
                
                # Map mode string to enum
                mode_map = {
                    "debate": DiscussionModeEnum.DEBATE,
                    "consensus": DiscussionModeEnum.CONSENSUS,
                    "review": DiscussionModeEnum.REVIEW,
                    "round_robin": DiscussionModeEnum.ROUND_ROBIN,
                    "expert_panel": DiscussionModeEnum.EXPERT_PANEL,
                }
                status_map = {
                    "initializing": DiscussionStatusEnum.INITIALIZING,
                    "running": DiscussionStatusEnum.RUNNING,
                    "stopped": DiscussionStatusEnum.STOPPED,
                    "completed": DiscussionStatusEnum.COMPLETED,
                    "failed": DiscussionStatusEnum.FAILED,
                }
                
                if db_discussion:
                    # Update existing
                    db_discussion.turns = [t.to_dict() for t in discussion.turns]
                    db_discussion.final_answer = discussion.final_answer
                    db_discussion.confidence_scores = discussion.confidence_scores
                    db_discussion.status = status_map.get(status, DiscussionStatusEnum.RUNNING)
                    if status in ["completed", "stopped"]:
                        db_discussion.completed_at = datetime.utcnow()
                else:
                    # Create new
                    db_discussion = DiscussionSessionModel(
                        id=uuid.UUID(discussion.discussion_id),
                        query=discussion.query,
                        mode=mode_map.get(discussion.mode.value, DiscussionModeEnum.CONSENSUS),
                        max_turns=discussion.metadata.get("max_turns", 3),
                        participating_models=discussion.participating_models,
                        turns=[t.to_dict() for t in discussion.turns],
                        final_answer=discussion.final_answer,
                        confidence_scores=discussion.confidence_scores,
                        status=status_map.get(status, DiscussionStatusEnum.INITIALIZING),
                        session_metadata=discussion.metadata,
                    )
                    session.add(db_discussion)
                
                await session.commit()
        except Exception as e:
            print(f"⚠️ Failed to persist discussion: {e}")
        
    async def stop_discussion(self, discussion_id: str) -> bool:
        """Stop a discussion immediately"""
        if discussion_id in self.active_discussions:
            self.stopped_discussions.add(discussion_id)
            discussion = self.active_discussions[discussion_id]
            discussion.phase = DiscussionPhase.COMPLETE
            discussion.completed_at = datetime.utcnow()
            discussion.final_answer = "[Discussion stopped by user]"
            
            # Persist stopped state
            await self.persist_discussion(discussion, status="stopped")
            
            await self.publish_update(discussion_id, "discussion_stopped", {
                "discussion": discussion.to_dict(),
                "stopped": True
            })
            return True
        return False
    
    def is_stopped(self, discussion_id: str) -> bool:
        """Check if a discussion has been stopped"""
        return discussion_id in self.stopped_discussions

    def get_available_models(self) -> List[Dict[str, str]]:
        """Get all available models for discussions"""
        models = []
        seen = set()
        
        # Default model
        default_model = self.multi_config.default_model
        if default_model not in seen:
            models.append({
                "model": default_model,
                "name": self.multi_config.model_names.get("default", default_model),
                "slot": "default"
            })
            seen.add(default_model)
        
        # Additional configured models
        for slot in ["1", "2", "3", "4", "5"]:
            model = self.multi_config.models.get(slot)
            if model and model not in seen:
                models.append({
                    "model": model,
                    "name": self.multi_config.model_names.get(slot, model),
                    "slot": slot
                })
                seen.add(model)
        
        return models

    async def list_discussions(
        self,
        limit: int = 50,
        status_filter: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """List past discussions from database"""
        try:
            async with AsyncSessionLocal() as session:
                from sqlalchemy import select, desc
                
                query = select(DiscussionSessionModel).order_by(
                    desc(DiscussionSessionModel.created_at)
                ).limit(limit)
                
                if status_filter:
                    status_map = {
                        "initializing": DiscussionStatusEnum.INITIALIZING,
                        "running": DiscussionStatusEnum.RUNNING,
                        "stopped": DiscussionStatusEnum.STOPPED,
                        "completed": DiscussionStatusEnum.COMPLETED,
                        "failed": DiscussionStatusEnum.FAILED,
                    }
                    if status_filter in status_map:
                        query = query.where(
                            DiscussionSessionModel.status == status_map[status_filter]
                        )
                
                result = await session.execute(query)
                discussions = result.scalars().all()
                return [d.to_dict() for d in discussions]
        except Exception as e:
            print(f"⚠️ Failed to list discussions: {e}")
            return []

    async def get_discussion_from_db(self, discussion_id: str) -> Optional[Dict[str, Any]]:
        """Get a discussion from database by ID"""
        try:
            async with AsyncSessionLocal() as session:
                from sqlalchemy import select
                
                result = await session.execute(
                    select(DiscussionSessionModel).where(
                        DiscussionSessionModel.id == uuid.UUID(discussion_id)
                    )
                )
                db_discussion = result.scalar_one_or_none()
                if db_discussion:
                    return db_discussion.to_dict()
                return None
        except Exception as e:
            print(f"⚠️ Failed to get discussion: {e}")
            return None

    async def create_discussion(
        self,
        query: str,
        mode: DiscussionMode = DiscussionMode.CONSENSUS,
        model_ids: Optional[List[str]] = None,
        max_turns: int = 3,
        conversation_history: Optional[List[Dict]] = None,
    ) -> Discussion:
        """
        Create and start a new multi-model discussion.
        
        Args:
            query: The user's question to discuss
            mode: How models should interact
            model_ids: Specific models to use (None = use all available)
            max_turns: Maximum discussion rounds
            conversation_history: Previous conversation for context
        """
        discussion_id = str(uuid.uuid4())
        
        # Get participating models
        available = self.get_available_models()
        if not model_ids:
            # Use up to 3 models by default
            participating = available[:3]
        else:
            participating = [m for m in available if m["model"] in model_ids]
            if not participating:
                participating = available[:2]
        
        # Assign roles based on mode
        participating = self._assign_roles(participating, mode)
        
        discussion = Discussion(
            discussion_id=discussion_id,
            query=query,
            mode=mode,
            participating_models=participating,
            metadata={
                "max_turns": max_turns,
                "conversation_history": conversation_history,
            }
        )
        
        self.active_discussions[discussion_id] = discussion
        
        # Persist initial state to database
        await self.persist_discussion(discussion, status="initializing")
        
        # Publish discussion started event
        await self.publish_update(discussion_id, "discussion_started", {
            "discussion": discussion.to_dict()
        })
        
        # Run the discussion asynchronously
        asyncio.create_task(self._run_discussion(discussion, max_turns))
        
        return discussion
    
    def _assign_roles(self, models: List[Dict], mode: DiscussionMode) -> List[Dict]:
        """Assign discussion roles to models based on mode"""
        roles_by_mode = {
            DiscussionMode.DEBATE: ["advocate", "critic", "judge"],
            DiscussionMode.CONSENSUS: ["contributor", "contributor", "synthesizer"],
            DiscussionMode.REVIEW: ["generator", "reviewer", "improver"],
            DiscussionMode.ROUND_ROBIN: ["contributor", "contributor", "contributor"],
            DiscussionMode.EXPERT_PANEL: ["analyst", "researcher", "synthesizer"],
        }
        
        roles = roles_by_mode.get(mode, ["contributor"] * len(models))
        
        for i, model in enumerate(models):
            model["role"] = roles[i % len(roles)]
        
        return models
    
    async def _run_discussion(self, discussion: Discussion, max_turns: int):
        """Execute the multi-model discussion"""
        try:
            discussion.phase = DiscussionPhase.GENERATING
            await self.publish_update(discussion.discussion_id, "phase_changed", {
                "phase": discussion.phase.value
            })
            
            # Persist running state
            await self.persist_discussion(discussion, status="running")
            
            # Run discussion turns
            for turn_num in range(1, max_turns + 1):
                # Check if stopped
                if self.is_stopped(discussion.discussion_id):
                    break
                
                turn = await self._execute_turn(discussion, turn_num)
                discussion.turns.append(turn)
                
                await self.publish_update(discussion.discussion_id, "turn_completed", {
                    "turn": turn.to_dict()
                })
                
                # Persist after each turn for recovery
                await self.persist_discussion(discussion, status="running")
                
                # Check for early consensus
                if turn.consensus_reached:
                    break
            
            # Synthesize final answer
            discussion.phase = DiscussionPhase.SYNTHESIZING
            await self.publish_update(discussion.discussion_id, "phase_changed", {
                "phase": discussion.phase.value
            })
            
            discussion.final_answer = await self._synthesize_answer(discussion)
            
            # Complete
            discussion.phase = DiscussionPhase.COMPLETE
            discussion.completed_at = datetime.utcnow()
            
            # Persist completed state
            await self.persist_discussion(discussion, status="completed")
            
            await self.publish_update(discussion.discussion_id, "discussion_completed", {
                "discussion": discussion.to_dict()
            })
            
        except Exception as e:
            print(f"❌ Discussion error: {e}")
            # Persist failed state
            await self.persist_discussion(discussion, status="failed")
            await self.publish_update(discussion.discussion_id, "error", {
                "error": str(e)
            })
    
    async def _execute_turn(self, discussion: Discussion, turn_number: int) -> DiscussionTurn:
        """Execute a single turn where all models respond"""
        turn = DiscussionTurn(turn_number=turn_number)
        
        # Get previous context
        previous_responses = []
        if discussion.turns:
            for prev_turn in discussion.turns:
                for resp in prev_turn.responses:
                    previous_responses.append(f"[{resp.model_name} ({resp.role})]: {resp.content}")
        
        # Each model responds based on their role and previous discussion
        for model_info in discussion.participating_models:
            response = await self._get_model_response(
                discussion=discussion,
                model_info=model_info,
                turn_number=turn_number,
                previous_responses=previous_responses,
            )
            turn.responses.append(response)
            
            # Stream the response as it's generated
            await self.publish_update(discussion.discussion_id, "model_response", {
                "turn": turn_number,
                "response": response.to_dict()
            })
            
            # Update previous responses for next model
            previous_responses.append(f"[{response.model_name} ({response.role})]: {response.content}")
        
        # Check for consensus
        if discussion.mode == DiscussionMode.CONSENSUS:
            turn.consensus_reached = await self._check_consensus(turn.responses)
        
        # Generate turn summary
        turn.summary = self._summarize_turn(turn)
        
        return turn
    
    async def _get_model_response(
        self,
        discussion: Discussion,
        model_info: Dict[str, str],
        turn_number: int,
        previous_responses: List[str],
    ) -> ModelResponse:
        """Get a single model's response with role-specific prompting"""
        
        model_name = model_info["name"]
        role = model_info["role"]
        model_id = model_info["model"]
        
        # Build role-specific system prompt
        system_prompt = self._get_role_prompt(discussion.mode, role, model_name)
        
        # Build conversation context
        context = ""
        if previous_responses:
            context = "Previous discussion:\n" + "\n".join(previous_responses[-6:]) + "\n\n"
        
        # Build user prompt
        if turn_number == 1:
            user_prompt = f"""Question: {discussion.query}

As {model_name} playing the role of {role}, provide your perspective on this question.
{f'Context from conversation: {discussion.metadata.get("conversation_history", [])}' if discussion.metadata.get("conversation_history") else ''}

Be concise but insightful. Share your unique perspective."""
        else:
            user_prompt = f"""Question: {discussion.query}

{context}

As {model_name} ({role}), respond to the discussion above. Consider what others have said and {'build on their ideas' if discussion.mode == DiscussionMode.CONSENSUS else 'challenge or refine their points'}."""

        # Stream response with real-time token updates
        content = ""
        tokens_used = 0
        
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{OLLAMA_URL}/api/generate",
                    json={
                        "model": model_id,
                        "prompt": user_prompt,
                        "system": system_prompt,
                        "stream": True,
                        "options": {
                            "temperature": 0.7,
                            "num_predict": 512,
                        }
                    },
                )
                
                async for line in response.aiter_lines():
                    # Check if stopped
                    if self.is_stopped(discussion.discussion_id):
                        content += "\n[Stopped by user]"
                        break
                    
                    if line:
                        try:
                            chunk = json.loads(line)
                            token = chunk.get("response", "")
                            content += token
                            tokens_used += 1
                            
                            # Stream token to UI
                            await self.publish_update(discussion.discussion_id, "token", {
                                "model_id": model_id,
                                "model_name": model_name,
                                "role": role,
                                "turn": turn_number,
                                "token": token,
                            })
                            
                            if chunk.get("done"):
                                break
                        except json.JSONDecodeError:
                            continue
                            
        except Exception as e:
            print(f"⚠️ Model {model_id} error: {e}")
            content = f"[Error: Model {model_name} failed to respond: {str(e)}]"
        
        return ModelResponse(
            model_id=model_id,
            model_name=model_name,
            role=role,
            content=content.strip(),
            tokens_used=tokens_used,
            phase=DiscussionPhase.GENERATING,
        )
    
    def _get_role_prompt(self, mode: DiscussionMode, role: str, model_name: str) -> str:
        """Generate role-specific system prompt"""
        
        base_prompts = {
            "advocate": f"""You are {model_name}, acting as an ADVOCATE in this discussion.
Your role is to present strong arguments in favor of a position.
- Make compelling, well-reasoned points
- Support your arguments with logic and examples
- Be persuasive but fair
- Acknowledge valid counterpoints while maintaining your position""",

            "critic": f"""You are {model_name}, acting as a CRITIC in this discussion.
Your role is to identify weaknesses and challenge assumptions.
- Point out logical flaws or oversights
- Ask probing questions
- Suggest alternative perspectives
- Be constructive, not just negative""",

            "judge": f"""You are {model_name}, acting as a JUDGE in this discussion.
Your role is to evaluate arguments fairly and guide toward resolution.
- Weigh different perspectives objectively
- Identify the strongest points from each side
- Look for common ground
- Help synthesize a balanced conclusion""",

            "contributor": f"""You are {model_name}, a CONTRIBUTOR in this collaborative discussion.
Your role is to add valuable insights to the conversation.
- Build on others' ideas constructively
- Offer unique perspectives
- Find connections between different viewpoints
- Help move toward consensus""",

            "synthesizer": f"""You are {model_name}, the SYNTHESIZER in this discussion.
Your role is to integrate different perspectives into a coherent answer.
- Identify key themes across responses
- Find common ground
- Reconcile differences where possible
- Create a unified, comprehensive answer""",

            "generator": f"""You are {model_name}, the initial GENERATOR in this review process.
Your role is to create the first draft response.
- Be thorough but not exhaustive
- Leave room for improvement
- Focus on accuracy and clarity
- Acknowledge areas of uncertainty""",

            "reviewer": f"""You are {model_name}, a REVIEWER in this process.
Your role is to critically evaluate and suggest improvements.
- Identify errors or inaccuracies
- Suggest specific improvements
- Point out missing information
- Maintain a constructive tone""",

            "improver": f"""You are {model_name}, the IMPROVER in this process.
Your role is to incorporate feedback and create the final version.
- Address critique points
- Integrate improvements
- Polish the final response
- Ensure coherence and quality""",

            "analyst": f"""You are {model_name}, an ANALYST on this expert panel.
Your role is to provide deep analytical insights.
- Break down complex issues
- Identify patterns and implications
- Provide data-driven perspectives
- Think critically and systematically""",

            "researcher": f"""You are {model_name}, a RESEARCHER on this expert panel.
Your role is to provide comprehensive background.
- Offer relevant context and information
- Consider multiple sources of knowledge
- Identify gaps in understanding
- Support claims with reasoning""",
        }
        
        return base_prompts.get(role, f"""You are {model_name}, participating in a multi-model discussion.
Provide thoughtful, helpful responses that advance the conversation.""")

    async def _check_consensus(self, responses: List[ModelResponse]) -> bool:
        """Check if models have reached consensus"""
        if len(responses) < 2:
            return False
        
        # Simple heuristic: check if responses have similar key points
        # In production, you'd use semantic similarity
        contents = [r.content.lower() for r in responses]
        
        # Check for agreement markers
        agreement_markers = ["agree", "correct", "right", "exactly", "yes", "indeed", "consensus"]
        disagreement_markers = ["disagree", "however", "but", "incorrect", "wrong", "no"]
        
        agreement_count = sum(
            1 for content in contents 
            if any(marker in content for marker in agreement_markers)
        )
        disagreement_count = sum(
            1 for content in contents 
            if any(marker in content for marker in disagreement_markers)
        )
        
        # Consensus if most models agree and few disagree
        return agreement_count >= len(responses) * 0.6 and disagreement_count < len(responses) * 0.3

    def _summarize_turn(self, turn: DiscussionTurn) -> str:
        """Generate a brief summary of the turn"""
        models = [r.model_name for r in turn.responses]
        roles = [r.role for r in turn.responses]
        
        return f"Turn {turn.turn_number}: {', '.join(models)} ({', '.join(roles)}) responded"

    async def _synthesize_answer(self, discussion: Discussion) -> str:
        """Synthesize final answer from all discussion turns"""
        
        # Collect all responses
        all_responses = []
        for turn in discussion.turns:
            for resp in turn.responses:
                all_responses.append(f"[{resp.model_name} - {resp.role}]: {resp.content}")
        
        discussion_text = "\n\n".join(all_responses)
        
        # Use the synthesizer model (or first available)
        synthesizer = next(
            (m for m in discussion.participating_models if m["role"] in ["synthesizer", "judge"]),
            discussion.participating_models[0]
        )
        
        synthesis_prompt = f"""Based on this multi-model discussion about: "{discussion.query}"

Discussion:
{discussion_text}

Please synthesize the key insights into a final, comprehensive answer. Include:
1. Main conclusions the models agreed on
2. Key insights from different perspectives
3. Any important caveats or nuances
4. A clear, actionable answer to the original question

Be concise but thorough."""

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                response = await client.post(
                    f"{OLLAMA_URL}/api/generate",
                    json={
                        "model": synthesizer["model"],
                        "prompt": synthesis_prompt,
                        "system": "You are an expert at synthesizing multiple perspectives into clear, comprehensive answers.",
                        "stream": True,
                        "options": {
                            "temperature": 0.5,
                            "num_predict": 1024,
                        }
                    },
                )
                
                final_answer = ""
                async for line in response.aiter_lines():
                    if line:
                        try:
                            chunk = json.loads(line)
                            token = chunk.get("response", "")
                            final_answer += token
                            
                            # Stream synthesis tokens
                            await self.publish_update(discussion.discussion_id, "synthesis_token", {
                                "token": token,
                            })
                            
                            if chunk.get("done"):
                                break
                        except json.JSONDecodeError:
                            continue
                
                return final_answer.strip()
                
        except Exception as e:
            print(f"⚠️ Synthesis error: {e}")
            # Fallback: just concatenate top responses
            return "\n\n".join([r.content for r in discussion.turns[-1].responses if r.content])

    def get_discussion(self, discussion_id: str) -> Optional[Discussion]:
        """Get a discussion by ID"""
        return self.active_discussions.get(discussion_id)

    async def close(self):
        """Clean up resources"""
        if self.redis_client:
            await self.redis_client.close()


# Global instance
_discussion_service: Optional[MultiModelDiscussionService] = None

def get_discussion_service() -> MultiModelDiscussionService:
    """Get or create the discussion service instance"""
    global _discussion_service
    if _discussion_service is None:
        _discussion_service = MultiModelDiscussionService()
    return _discussion_service
