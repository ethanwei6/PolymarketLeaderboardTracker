from fastapi import APIRouter

from app.models.domain import ConsensusPosition, DashboardSnapshot, ScanResponse, TraderSummary
from app.services.scanner import TraderIntelligenceService
from app.storage.repository import SnapshotRepository


router = APIRouter()
repository = SnapshotRepository()
repository.initialize()
intelligence_service = TraderIntelligenceService(repository)


@router.get("/snapshot", response_model=DashboardSnapshot)
def get_snapshot() -> DashboardSnapshot:
    return intelligence_service.latest_snapshot()


@router.get("/traders", response_model=list[TraderSummary])
def list_traders() -> list[TraderSummary]:
    return intelligence_service.latest_snapshot().traders


@router.get("/consensus", response_model=list[ConsensusPosition])
def list_consensus_positions() -> list[ConsensusPosition]:
    return intelligence_service.latest_snapshot().consensus_positions


@router.post("/scan", response_model=ScanResponse)
def run_scan() -> ScanResponse:
    return intelligence_service.run_scan()


@router.post("/reset", response_model=ScanResponse)
def reset_snapshot() -> ScanResponse:
    return intelligence_service.reset()
