"""ApexReport — the bundled three-audience output."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict


@dataclass
class ApexReport:
    """Bundles the three audience-specific reports plus the HTML dashboard."""

    leadership_markdown: str = ""
    engineering_markdown: str = ""
    product_markdown: str = ""
    html_dashboard: str = ""
    json_path: str = ""
    html_path: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "leadership_markdown": self.leadership_markdown,
            "engineering_markdown": self.engineering_markdown,
            "product_markdown": self.product_markdown,
            # html_dashboard is intentionally excluded from JSON dumps — it's
            # large and already lives at html_path.
            "json_path": self.json_path,
            "html_path": self.html_path,
        }
