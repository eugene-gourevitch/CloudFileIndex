"""Search API routes - the core functionality."""

from typing import Optional, List
from datetime import datetime
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, and_, func, text
from pydantic import BaseModel

from ...core.database import get_db
from ...models.user import User
from ...models.file_index import FileIndex, StorageSource, StorageType
from ..deps import get_current_user

router = APIRouter(prefix="/search", tags=["search"])


class FileSearchResult(BaseModel):
    """Search result item."""
    id: str
    filename: str
    file_path: str
    extension: Optional[str]
    size_bytes: Optional[int]
    modified_at: Optional[datetime]

    # AI metadata
    document_type: Optional[str]
    summary: Optional[str]
    project_name: Optional[str]
    client_name: Optional[str]
    keywords: Optional[List[str]]
    people: Optional[List[str]]
    companies: Optional[List[str]]

    # Source info
    storage_source_name: str
    storage_type: str

    # Relevance
    score: Optional[float] = None

    class Config:
        from_attributes = True


class SearchResponse(BaseModel):
    """Search response with results and metadata."""
    query: str
    total_results: int
    results: List[FileSearchResult]
    search_time_ms: float
    filters_applied: dict


@router.get("", response_model=SearchResponse)
async def search_files(
    q: str = Query(..., min_length=1, description="Search query"),
    document_type: Optional[str] = Query(None, description="Filter by document type"),
    project: Optional[str] = Query(None, description="Filter by project name"),
    client: Optional[str] = Query(None, description="Filter by client name"),
    source_type: Optional[StorageType] = Query(None, description="Filter by storage type"),
    source_id: Optional[str] = Query(None, description="Filter by specific storage source"),
    date_from: Optional[datetime] = Query(None, description="Modified after this date"),
    date_to: Optional[datetime] = Query(None, description="Modified before this date"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Search files using natural language query.

    Searches across:
    - Filename
    - Full text content
    - AI-extracted summary
    - Keywords, people, companies
    - Project and client names

    Supports filters for refining results.
    """
    import time
    start_time = time.time()

    # Build base query
    query = (
        select(FileIndex, StorageSource.name.label("source_name"), StorageSource.storage_type)
        .join(StorageSource)
        .where(FileIndex.user_id == user.id)
    )

    # Text search conditions
    search_term = f"%{q}%"
    text_conditions = or_(
        FileIndex.filename.ilike(search_term),
        FileIndex.summary.ilike(search_term),
        FileIndex.content_preview.ilike(search_term),
        FileIndex.project_name.ilike(search_term),
        FileIndex.client_name.ilike(search_term),
        func.array_to_string(FileIndex.keywords, ' ').ilike(search_term),
        func.array_to_string(FileIndex.people, ' ').ilike(search_term),
        func.array_to_string(FileIndex.companies, ' ').ilike(search_term),
    )
    query = query.where(text_conditions)

    # Apply filters
    filters_applied = {}

    if document_type:
        query = query.where(FileIndex.document_type == document_type)
        filters_applied["document_type"] = document_type

    if project:
        query = query.where(FileIndex.project_name.ilike(f"%{project}%"))
        filters_applied["project"] = project

    if client:
        query = query.where(FileIndex.client_name.ilike(f"%{client}%"))
        filters_applied["client"] = client

    if source_type:
        query = query.where(StorageSource.storage_type == source_type)
        filters_applied["source_type"] = source_type.value

    if source_id:
        query = query.where(FileIndex.storage_source_id == source_id)
        filters_applied["source_id"] = source_id

    if date_from:
        query = query.where(FileIndex.modified_at_source >= date_from)
        filters_applied["date_from"] = date_from.isoformat()

    if date_to:
        query = query.where(FileIndex.modified_at_source <= date_to)
        filters_applied["date_to"] = date_to.isoformat()

    # Count total results
    count_query = select(func.count()).select_from(query.subquery())
    total_result = await db.execute(count_query)
    total_count = total_result.scalar()

    # Order by relevance (modified date for now, will add vector similarity)
    query = query.order_by(FileIndex.modified_at_source.desc().nullslast())

    # Pagination
    query = query.limit(limit).offset(offset)

    # Execute
    result = await db.execute(query)
    rows = result.all()

    # Format results
    results = []
    for row in rows:
        file_idx = row[0]
        source_name = row[1]
        storage_type = row[2]

        results.append(FileSearchResult(
            id=str(file_idx.id),
            filename=file_idx.filename,
            file_path=file_idx.file_path,
            extension=file_idx.extension,
            size_bytes=file_idx.size_bytes,
            modified_at=file_idx.modified_at_source,
            document_type=file_idx.document_type,
            summary=file_idx.summary,
            project_name=file_idx.project_name,
            client_name=file_idx.client_name,
            keywords=file_idx.keywords,
            people=file_idx.people,
            companies=file_idx.companies,
            storage_source_name=source_name,
            storage_type=storage_type.value,
        ))

    search_time = (time.time() - start_time) * 1000

    return SearchResponse(
        query=q,
        total_results=total_count,
        results=results,
        search_time_ms=search_time,
        filters_applied=filters_applied
    )


@router.get("/semantic", response_model=SearchResponse)
async def semantic_search(
    q: str = Query(..., min_length=1, description="Natural language query"),
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Semantic search using AI embeddings.

    Finds conceptually similar documents even if they don't contain
    the exact search terms.
    """
    import time
    from ...services.ai_service import AIService

    start_time = time.time()

    # Get embedding for query
    ai_service = AIService()
    query_embedding = await ai_service.get_embedding(q)

    if not query_embedding:
        raise HTTPException(status_code=500, detail="Failed to generate query embedding")

    # Vector similarity search using pgvector
    # Uses cosine distance: <=> operator
    query = text("""
        SELECT
            f.id, f.filename, f.file_path, f.extension, f.size_bytes,
            f.modified_at_source, f.document_type, f.summary, f.project_name,
            f.client_name, f.keywords, f.people, f.companies,
            s.name as source_name, s.storage_type,
            1 - (f.embedding <=> :query_vector) as similarity
        FROM file_index f
        JOIN storage_sources s ON f.storage_source_id = s.id
        WHERE f.user_id = :user_id
          AND f.embedding IS NOT NULL
        ORDER BY f.embedding <=> :query_vector
        LIMIT :limit
    """)

    result = await db.execute(
        query,
        {
            "query_vector": str(query_embedding),
            "user_id": str(user.id),
            "limit": limit
        }
    )
    rows = result.fetchall()

    results = []
    for row in rows:
        results.append(FileSearchResult(
            id=str(row.id),
            filename=row.filename,
            file_path=row.file_path,
            extension=row.extension,
            size_bytes=row.size_bytes,
            modified_at=row.modified_at_source,
            document_type=row.document_type,
            summary=row.summary,
            project_name=row.project_name,
            client_name=row.client_name,
            keywords=row.keywords,
            people=row.people,
            companies=row.companies,
            storage_source_name=row.source_name,
            storage_type=row.storage_type,
            score=float(row.similarity) if row.similarity else None
        ))

    search_time = (time.time() - start_time) * 1000

    return SearchResponse(
        query=q,
        total_results=len(results),
        results=results,
        search_time_ms=search_time,
        filters_applied={"type": "semantic"}
    )


@router.get("/suggest")
async def search_suggestions(
    q: str = Query(..., min_length=1),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get search suggestions based on partial query."""
    search_term = f"{q}%"

    # Get suggestions from various fields
    suggestions = set()

    # Filenames
    result = await db.execute(
        select(FileIndex.filename)
        .where(FileIndex.user_id == user.id)
        .where(FileIndex.filename.ilike(search_term))
        .limit(5)
    )
    suggestions.update(row[0] for row in result.all())

    # Projects
    result = await db.execute(
        select(FileIndex.project_name)
        .where(FileIndex.user_id == user.id)
        .where(FileIndex.project_name.ilike(search_term))
        .where(FileIndex.project_name.isnot(None))
        .distinct()
        .limit(5)
    )
    suggestions.update(row[0] for row in result.all() if row[0])

    # Clients
    result = await db.execute(
        select(FileIndex.client_name)
        .where(FileIndex.user_id == user.id)
        .where(FileIndex.client_name.ilike(search_term))
        .where(FileIndex.client_name.isnot(None))
        .distinct()
        .limit(5)
    )
    suggestions.update(row[0] for row in result.all() if row[0])

    return {"suggestions": sorted(list(suggestions))[:10]}


@router.get("/filters")
async def get_available_filters(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get available filter values for the current user's files."""
    filters = {}

    # Document types
    result = await db.execute(
        select(FileIndex.document_type, func.count(FileIndex.id))
        .where(FileIndex.user_id == user.id)
        .where(FileIndex.document_type.isnot(None))
        .group_by(FileIndex.document_type)
        .order_by(func.count(FileIndex.id).desc())
    )
    filters["document_types"] = [{"value": r[0], "count": r[1]} for r in result.all()]

    # Projects
    result = await db.execute(
        select(FileIndex.project_name, func.count(FileIndex.id))
        .where(FileIndex.user_id == user.id)
        .where(FileIndex.project_name.isnot(None))
        .group_by(FileIndex.project_name)
        .order_by(func.count(FileIndex.id).desc())
        .limit(20)
    )
    filters["projects"] = [{"value": r[0], "count": r[1]} for r in result.all()]

    # Clients
    result = await db.execute(
        select(FileIndex.client_name, func.count(FileIndex.id))
        .where(FileIndex.user_id == user.id)
        .where(FileIndex.client_name.isnot(None))
        .group_by(FileIndex.client_name)
        .order_by(func.count(FileIndex.id).desc())
        .limit(20)
    )
    filters["clients"] = [{"value": r[0], "count": r[1]} for r in result.all()]

    # Storage sources
    result = await db.execute(
        select(StorageSource.id, StorageSource.name, StorageSource.storage_type, func.count(FileIndex.id))
        .join(FileIndex)
        .where(StorageSource.user_id == user.id)
        .group_by(StorageSource.id, StorageSource.name, StorageSource.storage_type)
    )
    filters["sources"] = [
        {"id": str(r[0]), "name": r[1], "type": r[2].value, "count": r[3]}
        for r in result.all()
    ]

    return filters
