from fastapi import APIRouter, HTTPException, Request

from app.db.base import DatabaseProtocol
from app.schemas import DatabaseSchemaResponse, TableSchema

router = APIRouter()


def get_database(request: Request) -> DatabaseProtocol:
    database = request.app.state.database
    if database is None:
        raise HTTPException(503, "Database unavailable")
    return database


@router.get("/schema", response_model=DatabaseSchemaResponse)
def schema(request: Request) -> DatabaseSchemaResponse:
    return get_database(request).get_schema()


@router.get("/schema/{table_name}", response_model=TableSchema)
def table_schema(request: Request, table_name: str) -> TableSchema:
    table = get_database(request).get_table_schema(table_name)
    if table is None:
        raise HTTPException(404, f"Table '{table_name}' not found")
    return table
