from __future__ import annotations

from typing import TypedDict


class PresetConfig(TypedDict):
    selector: str
    fields: str


PRESETS: dict[str, PresetConfig] = {
    "shopify": {
        "selector": ".grid__item, .product-card, [data-product]",
        "fields": "title:a,price:.money,.price-item",
    },
    "woocommerce": {
        "selector": "li.product",
        "fields": "title:.woocommerce-loop-product__title,price:.price,url:a.woocommerce-LoopProduct-link@href",
    },
}


def apply_preset(name: str) -> PresetConfig:
    key = name.lower().strip()
    if key not in PRESETS:
        allowed = ", ".join(sorted(PRESETS))
        raise ValueError(f"preset desconocido {name!r}. Usa: {allowed}")
    return PRESETS[key]
