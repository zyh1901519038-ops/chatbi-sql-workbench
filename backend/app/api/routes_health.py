from fastapi import APIRouter, Request

from app.schemas import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    settings = request.app.state.settings
    database = request.app.state.database
    schema = database.get_schema() if database else None
    return HealthResponse(
        status="ok" if database and request.app.state.engine else "degraded",
        version=request.app.version,
        public_demo_mode=settings.public_demo_mode,
        table_count=schema.table_count if schema else 0,
        row_count=schema.total_rows if schema else 0,
        llm_configured=bool(settings.llm_api_key),
        demo_rate_limit_rpm=settings.demo_rate_limit_rpm,
    )
