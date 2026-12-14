"""Registry of supported ATS adapters."""

from __future__ import annotations

from .ashby import AshbyAdapter
from .bamboohr import BambooHRAdapter
from .base import AtsAdapter, FetchContext
from .breezy import BreezyAdapter
from .easycruit import EasyCruitAdapter
from .gem import GemAdapter
from .greenhouse import GreenhouseAdapter
from .jazzhr import JazzHRAdapter
from .jobylon import JobylonAdapter
from .lever import LeverAdapter
from .personio import PersonioAdapter
from .pinpoint import PinpointAdapter
from .reachmee import ReachMeeAdapter
from .recruitee import RecruiteeAdapter
from .rippling import RipplingAdapter
from .smartrecruiters import SmartRecruitersAdapter
from .teamtailor import TeamtailorAdapter
from .varbi import VarbiAdapter
from .workable import WorkableAdapter
from .workday import WorkdayAdapter

ADAPTERS: dict[str, AtsAdapter] = {
    adapter.name: adapter
    for adapter in (
        GreenhouseAdapter(),
        LeverAdapter(),
        AshbyAdapter(),
        WorkdayAdapter(),
        SmartRecruitersAdapter(),
        RecruiteeAdapter(),
        WorkableAdapter(),
        PersonioAdapter(),
        TeamtailorAdapter(),
        EasyCruitAdapter(),
        JobylonAdapter(),
        ReachMeeAdapter(),
        VarbiAdapter(),
        BambooHRAdapter(),
        BreezyAdapter(),
        PinpointAdapter(),
        RipplingAdapter(),
        JazzHRAdapter(),
        GemAdapter(),
    )
}

__all__ = ["ADAPTERS", "AtsAdapter", "FetchContext"]
