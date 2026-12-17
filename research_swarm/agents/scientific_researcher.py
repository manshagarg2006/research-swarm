"""Scientific Research Scout: preprints and biomedical/scientific indexes."""

from __future__ import annotations

from .web_researcher import SearchingAgent


class ScientificScoutAgent(SearchingAgent):
    styles = ["academic"]
