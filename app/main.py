from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.api.auth import router as auth_router
from app.api.applications import router as applications_router
from app.api.standard_fields import router as standard_fields_router
from app.api.llm_config import router as llm_config_router
from app.api.instances import router as instances_router
from app.api.users import router as users_router
from app.api.roles import router as roles_router
from app.api.context_objects import router as context_objects_router
from app.api.context_objects import relationships_router
from app.api.context_objects import identity_fields_router
from app.api.connectors import router as connectors_router
from app.api.insights import router as insights_router
from app.api.approvals import router as approvals_router
from app.api.reasoning_jobs import router as reasoning_jobs_router
from app.api.ask import router as ask_router
from app.api.knowledge_sources import router as knowledge_sources_router

app = FastAPI(
    title="ContextIQ",
    description="AI reasoning platform for contract compliance",
    version="0.1.0",
    debug=settings.debug,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth_router)
app.include_router(applications_router)
app.include_router(standard_fields_router)
app.include_router(llm_config_router)
app.include_router(instances_router)
app.include_router(users_router)
app.include_router(roles_router)
app.include_router(context_objects_router)
app.include_router(relationships_router)
app.include_router(identity_fields_router)
app.include_router(connectors_router)
app.include_router(insights_router)
app.include_router(approvals_router)
app.include_router(reasoning_jobs_router)
app.include_router(ask_router)
app.include_router(knowledge_sources_router)


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return JSONResponse(
        status_code=200,
        content={"status": "healthy"},
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
