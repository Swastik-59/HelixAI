"""Workflow Template API routes"""
from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, update
from typing import List, Optional, Dict, Any
import uuid

from orchestrator.db.database import AsyncSessionLocal
from orchestrator.db.models import WorkflowTemplate

router = APIRouter(prefix="/api/v1/templates", tags=["templates"])


async def get_db():
    """Database dependency"""
    async with AsyncSessionLocal() as session:
        yield session


from pydantic import BaseModel


class CreateTemplateRequest(BaseModel):
    """Request model for creating a template"""
    name: str
    steps: List[Dict[str, Any]]
    description: Optional[str] = None
    input_schema: Optional[Dict[str, Any]] = None
    category: Optional[str] = None
    tags: Optional[List[str]] = None


@router.post("", status_code=201)
async def create_template(
    request: CreateTemplateRequest,
    db: AsyncSession = Depends(get_db)
):
    """Create a new workflow template"""
    try:
        template = WorkflowTemplate(
            name=request.name,
            description=request.description,
            steps_json=request.steps,
            input_schema=request.input_schema or {},
            category=request.category,
            tags=request.tags or [],
            use_count=0
        )
        
        db.add(template)
        await db.commit()
        await db.refresh(template)
        
        return template.to_dict()
    
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("")
async def list_templates(
    category: Optional[str] = None,
    tag: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """List all workflow templates"""
    try:
        query = select(WorkflowTemplate)
        
        if category:
            query = query.where(WorkflowTemplate.category == category)
        
        if tag:
            # Filter by tag (JSON contains)
            query = query.where(WorkflowTemplate.tags.contains([tag]))
        
        query = query.order_by(WorkflowTemplate.created_at.desc()).limit(limit).offset(offset)
        
        result = await db.execute(query)
        templates = result.scalars().all()
        
        return {
            "templates": [t.to_dict() for t in templates],
            "count": len(templates)
        }
    
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{template_id}")
async def get_template(
    template_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Get a specific template"""
    try:
        result = await db.execute(
            select(WorkflowTemplate).where(WorkflowTemplate.id == uuid.UUID(template_id))
        )
        template = result.scalar_one_or_none()
        
        if not template:
            raise HTTPException(status_code=404, detail="Template not found")
        
        return template.to_dict()
    
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid template ID")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class UpdateTemplateRequest(BaseModel):
    """Request model for updating a template"""
    name: Optional[str] = None
    description: Optional[str] = None
    steps: Optional[List[Dict[str, Any]]] = None
    input_schema: Optional[Dict[str, Any]] = None
    category: Optional[str] = None
    tags: Optional[List[str]] = None


@router.put("/{template_id}")
async def update_template(
    template_id: str,
    request: UpdateTemplateRequest,
    db: AsyncSession = Depends(get_db)
):
    """Update a template"""
    try:
        result = await db.execute(
            select(WorkflowTemplate).where(WorkflowTemplate.id == uuid.UUID(template_id))
        )
        template = result.scalar_one_or_none()
        
        if not template:
            raise HTTPException(status_code=404, detail="Template not found")
        
        if request.name is not None:
            template.name = request.name
        if request.description is not None:
            template.description = request.description
        if request.steps is not None:
            template.steps_json = request.steps
        if request.input_schema is not None:
            template.input_schema = request.input_schema
        if request.category is not None:
            template.category = request.category
        if request.tags is not None:
            template.tags = request.tags
        
        await db.commit()
        await db.refresh(template)
        
        return template.to_dict()
    
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid template ID")
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{template_id}")
async def delete_template(
    template_id: str,
    db: AsyncSession = Depends(get_db)
):
    """Delete a template"""
    try:
        result = await db.execute(
            delete(WorkflowTemplate).where(WorkflowTemplate.id == uuid.UUID(template_id))
        )
        
        if result.rowcount == 0:
            raise HTTPException(status_code=404, detail="Template not found")
        
        await db.commit()
        
        return {"message": "Template deleted successfully", "id": template_id}
    
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid template ID")
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{template_id}/instantiate")
async def instantiate_template(
    template_id: str,
    input_values: Optional[Dict[str, Any]] = None,
    db: AsyncSession = Depends(get_db)
):
    """Instantiate a template with provided input values"""
    try:
        result = await db.execute(
            select(WorkflowTemplate).where(WorkflowTemplate.id == uuid.UUID(template_id))
        )
        template = result.scalar_one_or_none()
        
        if not template:
            raise HTTPException(status_code=404, detail="Template not found")
        
        # Increment use count
        template.use_count += 1
        await db.commit()
        
        # Build workflow steps from template
        steps = template.steps_json.copy()
        
        # Variable substitution if input_values provided
        if input_values:
            steps = substitute_variables(steps, input_values)
        
        return {
            "template_id": str(template.id),
            "template_name": template.name,
            "steps": steps,
            "metadata": {
                "category": template.category,
                "description": template.description,
            }
        }
    
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid template ID")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def substitute_variables(steps: List[Dict[str, Any]], values: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Replace template variables with actual values"""
    import json
    import re
    
    # Convert to JSON string for easy replacement
    steps_str = json.dumps(steps)
    
    # Replace {{variable}} patterns
    for key, value in values.items():
        pattern = f"{{{{{key}}}}}"
        steps_str = steps_str.replace(pattern, str(value))
    
    return json.loads(steps_str)
