from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

ASHARE_RED = "#e03131"
ASHARE_GREEN = "#2b8a3e"
ASHARE_ORANGE = "#e67700"
ASHARE_BLUE = "#1c7ed6"
ASHARE_GREY = "#868e96"


def build_dashboard_url(
    base_url: str,
    path: str = "/",
    query: dict[str, str] | None = None,
) -> str:
    """规范拼接看板跳转链接（去除多余斜杠，空 base_url 返回空串）"""
    clean_base = (base_url or "").strip().rstrip("/")
    if not clean_base:
        return ""
    norm_path = "/" + path.lstrip("/") if path else "/"
    url = f"{clean_base}{norm_path}"
    if query:
        filtered = {k: v for k, v in query.items() if v}
        if filtered:
            url = f"{url}?{urlencode(filtered)}"
    return url


def short_etf_label(name: str, code: str) -> str:
    clean = name.replace("ETF", "").strip()
    if len(clean) > 6:
        clean = clean[:6]
    return f"{clean}({code[-3:]})" if clean else code


def color_md(text: str, color: str) -> str:
    return f"<font color='{color}'>{text}</font>"


def signed_value_md(
    val: float, unit: str = "%", decimals: int = 2, *, bold: bool = True
) -> str:
    text = f"{val:+.{decimals}f}{unit}"
    colored = color_md(text, "red" if val > 0 else ("green" if val < 0 else "grey"))
    return f"**{colored}**" if bold else colored


def signed_pct_md(val: float, decimals: int = 2, *, bold: bool = True) -> str:
    return signed_value_md(val, "%", decimals, bold=bold)


def kpi_column_set(
    items: list[tuple[str, str]],
    *,
    background_style: str = "grey",
) -> dict[str, Any]:
    """生成 3–4 列大字加粗 KPI 分栏（Card 2.0 column_set，移动端 2 列并排、桌面端自适应展开）"""
    columns = [
        {
            "tag": "column",
            "width": "weighted",
            "weight": 1,
            "vertical_align": "top",
            "elements": [
                {
                    "tag": "markdown",
                    "content": f"<font color='grey'>{label}</font>",
                    "text_size": "notation",
                    "text_align": "left",
                },
                {
                    "tag": "markdown",
                    "content": value_md,
                    "text_size": "heading",
                    "text_align": "left",
                },
            ],
        }
        for label, value_md in items
    ]
    return {
        "tag": "column_set",
        "flex_mode": "bisect" if len(items) >= 4 else "trisect",
        "background_style": background_style,
        "horizontal_spacing": "8px",
        "columns": columns,
    }


def vchart_line_card_element(
    title: str,
    points: list[dict[str, Any]],
    *,
    color: str = ASHARE_RED,
    pre_close: float = 0.0,
) -> dict[str, Any] | None:
    """生成纯静态 JSON 的飞书原生 VChart 分时折线/面积图；点位不足 2 个时返回 None 优雅省略"""
    valid_pts = [
        {"time": str(p["time"]), "price": round(float(p["price"]), 4)}
        for p in points
        if p.get("time") and p.get("price") is not None and float(p["price"]) > 0
    ]
    if len(valid_pts) < 2:
        return None

    ref_price = round(pre_close, 4) if pre_close > 0 else valid_pts[0]["price"]
    ref_label = f"昨收 {ref_price:.3f}" if pre_close > 0 else f"起点 {ref_price:.3f}"

    spec: dict[str, Any] = {
        "type": "area",
        "title": {"visible": True, "text": title},
        "data": {"values": valid_pts},
        "xField": "time",
        "yField": "price",
        "color": [color],
        "point": {"visible": False},
        "line": {"style": {"lineWidth": 2}},
        "area": {"style": {"fillOpacity": 0.14}},
        "axes": [
            {"orient": "left", "zero": False, "nice": True},
            {"orient": "bottom", "label": {"autoLimit": True, "autoRotate": False}},
        ],
        "markLine": [
            {
                "y": ref_price,
                "line": {"style": {"stroke": ASHARE_GREY, "lineDash": [4, 4], "lineWidth": 1}},
                "label": {
                    "visible": True,
                    "position": "insideEndTop",
                    "text": ref_label,
                    "style": {"fill": ASHARE_GREY, "fontSize": 10},
                },
            }
        ],
    }
    return {
        "tag": "chart",
        "aspect_ratio": "16:9",
        "preview": True,
        "chart_spec": spec,
    }


def vchart_bar_card_element(
    title: str,
    rows: list[dict[str, Any]],
    *,
    x_field: str,
    y_field: str,
    color: str | None = None,
    series_field: str | None = None,
    color_domain: list[str] | None = None,
    color_range: list[str] | None = None,
) -> dict[str, Any] | None:
    """生成纯静态 JSON 的飞书原生 VChart 柱状图；空列表返回 None 优雅省略"""
    if not rows:
        return None

    spec: dict[str, Any] = {
        "type": "bar",
        "title": {"visible": True, "text": title},
        "data": {"values": rows},
        "xField": x_field,
        "yField": y_field,
        "label": {"visible": True, "position": "top"},
        "axes": [
            {"orient": "left", "nice": True},
            {"orient": "bottom", "label": {"autoLimit": True, "autoRotate": False}},
        ],
    }
    if series_field:
        spec["seriesField"] = series_field
        if color_domain and color_range:
            spec["color"] = {"type": "ordinal", "domain": color_domain, "range": color_range}
        spec["legends"] = {"visible": False}
    elif color:
        spec["color"] = [color]

    return {
        "tag": "chart",
        "aspect_ratio": "16:9",
        "preview": True,
        "chart_spec": spec,
    }


def table_card_element(
    columns: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    *,
    page_size: int = 10,
    freeze_first_column: bool = True,
) -> dict[str, Any]:
    """生成飞书 Card 2.0 原生对齐表格（page_size 严格限制在飞书规范 [1, 10] 内，超 10 行由飞书自动分页）"""
    return {
        "tag": "table",
        "page_size": min(10, max(1, page_size)),
        "row_height": "low",
        "freeze_first_column": freeze_first_column,
        "header_style": {
            "text_align": "left",
            "background_style": "grey",
            "bold": True,
        },
        "columns": columns,
        "rows": rows,
    }


def collapsible_panel_element(
    title: str,
    elements: list[dict[str, Any]],
    *,
    expanded: bool = False,
) -> dict[str, Any]:
    """生成默认收起的 Card 2.0 折叠面板"""
    return {
        "tag": "collapsible_panel",
        "expanded": expanded,
        "background_color": "grey",
        "header": {
            "title": {"tag": "plain_text", "content": title},
            "vertical_align": "center",
        },
        "border": {"color": "grey", "corner_radius": "6px"},
        "elements": elements,
    }


def open_url_button_element(label: str, url: str) -> dict[str, Any]:
    """生成 Card 2.0 跳转按钮（open_url behavior）"""
    return {
        "tag": "button",
        "text": {"tag": "plain_text", "content": label},
        "type": "primary_filled",
        "width": "fill",
        "behaviors": [
            {
                "type": "open_url",
                "default_url": url,
                "pc_url": url,
                "ios_url": url,
                "android_url": url,
            }
        ],
    }


def build_card_v2(
    *,
    title: str,
    template: str,
    elements: list[dict[str, Any]],
    subtitle: str = "",
    tags: list[tuple[str, str]] | None = None,
    footer: str = "",
    button_label: str = "",
    button_url: str = "",
) -> dict[str, Any]:
    """统一封装飞书 Card JSON 2.0 顶层结构"""
    header: dict[str, Any] = {
        "title": {"tag": "plain_text", "content": title},
        "template": template,
    }
    if subtitle:
        header["subtitle"] = {"tag": "plain_text", "content": subtitle}
    if tags:
        header["text_tag_list"] = [
            {
                "tag": "text_tag",
                "text": {"tag": "plain_text", "content": label},
                "color": color,
            }
            for label, color in tags[:3]
        ]

    body_elements = [el for el in elements if el is not None]
    if button_label and button_url:
        body_elements.append(open_url_button_element(button_label, button_url))
    if footer:
        body_elements.append(
            {
                "tag": "markdown",
                "content": f"<font color='grey'>{footer}</font>",
                "text_size": "notation",
            }
        )

    return {
        "schema": "2.0",
        "config": {"update_multi": True, "width_mode": "default"},
        "header": header,
        "body": {"elements": body_elements},
    }
