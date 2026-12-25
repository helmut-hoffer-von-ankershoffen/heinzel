"""Contributions: status items, actions and widgets a module adds to the web app, as data (ADR 0056).

A contribution is a pure view over one of the module's own read-only operations: `system.ui` runs the operation the
way a head does (validation, injection, capability handles, `optional=True`) and hands its result to the view, which
returns one of the closed shapes below or None. The app renders the shapes itself; a plugin never ships code for it.
Every text is cleaned and length-limited, every link is https or an in-app path, and every effect is one of four kinds,
so what reaches the browser is data a strict model accepted.

This is the published path: the shapes and effects live in `heinzel.spec._contributions` and
`heinzel.spec._contribution_items`, the lets in `heinzel.spec._look_lets`. Every class and function keeps this module
as its `__module__`, and setting a name the moved checks read at call time here (a test's `monkeypatch`) still
reaches them.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from types import MappingProxyType
from typing import Annotated, Any, Literal, Self, get_args
from urllib.parse import urlsplit
from zoneinfo import available_timezones

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

import heinzel.spec._contribution_items as _items
import heinzel.spec._contributions as _shapes
import heinzel.spec._look_lets as _lets
from heinzel.kernel._lets import NAME_PATTERN, Let, host_of
from heinzel.spec._contribution_items import (
    Badge,
    CardWidget,
    DetailLine,
    HeinzelLook,
    ListEntry,
    ListWidget,
    Live,
    LiveClock,
    LiveTime,
    LiveUntil,
    NavSettings,
    StatusItem,
    TextWidget,
    ToggleControl,
    View,
    Widget,
    WidgetAction,
    WidgetHeinzel,
    WidgetView,
    WidgetViews,
)
from heinzel.spec._contributions import (
    _INTERNAL_WORDS,
    COMMAND,
    ICONS,
    IN_APP_PATH,
    MAX_ABOUT,
    MAX_ACTIONS,
    MAX_ARGUMENT_BYTES,
    MAX_ARGUMENT_DEPTH,
    MAX_BADGE,
    MAX_BODY,
    MAX_CHART_POINTS,
    MAX_CHART_STRIPS,
    MAX_COMMAND,
    MAX_DETAIL,
    MAX_GRAPHIC_DETAIL,
    MAX_GRAPHIC_ROWS,
    MAX_ITEM_ACTIONS,
    MAX_ITEMS,
    MAX_LONG_TEXT,
    MAX_PANE_LINE,
    MAX_PER_MODULE,
    MAX_TEXT,
    MAX_URL,
    MAX_VALUE,
    MAX_VIEWS,
    ORDER_DEFAULT,
    ORDER_MAX,
    ORDER_MIN,
    SLOTS,
    STATUS_REFRESH,
    WIDGET_REFRESH,
    About,
    Accessory,
    Avatar,
    Body,
    ChartPoint,
    ChartRange,
    ChartStrip,
    ChartWidget,
    GraphicRow,
    GraphicWidget,
    Icon,
    JsonArgument,
    Link,
    MetricWidget,
    Navigate,
    OpenUrl,
    PaneLine,
    ProgressWidget,
    Scalar,
    ShareBar,
    ShareSegment,
    Size,
    Slot,
    Sparkline,
    StatusMeter,
    Text,
    Timeline,
    TimelineKind,
    TimelineSegment,
    Tone,
    Value,
    _argument,
    _one_line,
    _paragraph,
    _plain_words,
    link_problem,
)
from heinzel.spec._effects import Effect, OperationCall, RunCommand, RunOperation
from heinzel.spec._look_lets import ActionLet, ContributionLet, NavLet, StatusLet, WidgetLet, refresh_problem
from heinzel.spec._model import BaseModel
from heinzel.spec._published import PatchPoints, keep_patch_points

# Private names of the historical module, kept for code that imported them from here.
_Data = _shapes._Data  # noqa: SLF001 - the historical private name
_NavData = _items._NavData  # noqa: SLF001
_SEGMENT = _shapes._SEGMENT  # noqa: SLF001
_QUERY = _shapes._QUERY  # noqa: SLF001
_UNSAFE = _shapes._UNSAFE  # noqa: SLF001
_https_problem = _shapes._https_problem  # noqa: SLF001
_link = _shapes._link  # noqa: SLF001
_url = _shapes._url  # noqa: SLF001
_path = _shapes._path  # noqa: SLF001
_zone = _shapes._zone  # noqa: SLF001
_command = _shapes._command  # noqa: SLF001
_badge = _items._badge  # noqa: SLF001
_source = _lets._source  # noqa: SLF001

# Explicit historical re-exports.
__all__ = [
    "COMMAND",
    "ICONS",
    "IN_APP_PATH",
    "MAX_ABOUT",
    "MAX_ACTIONS",
    "MAX_ARGUMENT_BYTES",
    "MAX_ARGUMENT_DEPTH",
    "MAX_BADGE",
    "MAX_BODY",
    "MAX_CHART_POINTS",
    "MAX_CHART_STRIPS",
    "MAX_COMMAND",
    "MAX_DETAIL",
    "MAX_GRAPHIC_DETAIL",
    "MAX_GRAPHIC_ROWS",
    "MAX_ITEMS",
    "MAX_ITEM_ACTIONS",
    "MAX_LONG_TEXT",
    "MAX_PANE_LINE",
    "MAX_PER_MODULE",
    "MAX_TEXT",
    "MAX_URL",
    "MAX_VALUE",
    "MAX_VIEWS",
    "NAME_PATTERN",
    "ORDER_DEFAULT",
    "ORDER_MAX",
    "ORDER_MIN",
    "SLOTS",
    "STATUS_REFRESH",
    "WIDGET_REFRESH",
    "_INTERNAL_WORDS",
    "About",
    "Accessory",
    "ActionLet",
    "AfterValidator",
    "Annotated",
    "Any",
    "Avatar",
    "AwareDatetime",
    "Badge",
    "BaseModel",
    "BeforeValidator",
    "Body",
    "Callable",
    "CardWidget",
    "ChartPoint",
    "ChartRange",
    "ChartStrip",
    "ChartWidget",
    "ConfigDict",
    "ContributionLet",
    "DetailLine",
    "Effect",
    "Field",
    "GraphicRow",
    "GraphicWidget",
    "HeinzelLook",
    "Icon",
    "JsonArgument",
    "Let",
    "Link",
    "ListEntry",
    "ListWidget",
    "Literal",
    "Live",
    "LiveClock",
    "LiveTime",
    "LiveUntil",
    "Mapping",
    "MappingProxyType",
    "MetricWidget",
    "NavLet",
    "NavSettings",
    "Navigate",
    "OpenUrl",
    "OperationCall",
    "PaneLine",
    "ProgressWidget",
    "RunCommand",
    "RunOperation",
    "Scalar",
    "Self",
    "ShareBar",
    "ShareSegment",
    "Size",
    "Slot",
    "Sparkline",
    "StatusItem",
    "StatusLet",
    "StatusMeter",
    "StrictBool",
    "StrictFloat",
    "StrictInt",
    "Text",
    "TextWidget",
    "Timeline",
    "TimelineKind",
    "TimelineSegment",
    "ToggleControl",
    "Tone",
    "Value",
    "View",
    "Widget",
    "WidgetAction",
    "WidgetHeinzel",
    "WidgetLet",
    "WidgetView",
    "WidgetViews",
    "_argument",
    "_one_line",
    "_paragraph",
    "_plain_words",
    "available_timezones",
    "dataclass",
    "field",
    "get_args",
    "host_of",
    "link_problem",
    "model_validator",
    "re",
    "refresh_problem",
    "timedelta",
    "urlsplit",
]

# The globals the moved checks read when they run, so a patch here reaches the leaf that reads it.
_PATCH_POINTS: PatchPoints = {
    "COMMAND": ((_shapes, "COMMAND"),),
    "ICONS": ((_lets, "ICONS"),),
    "IN_APP_PATH": ((_shapes, "IN_APP_PATH"),),
    "MAX_COMMAND": ((_shapes, "MAX_COMMAND"),),
    "MAX_URL": ((_shapes, "MAX_URL"),),
    "MappingProxyType": ((_lets, "MappingProxyType"),),
    "NAME_PATTERN": ((_lets, "NAME_PATTERN"),),
    "ORDER_MAX": ((_lets, "ORDER_MAX"),),
    "ORDER_MIN": ((_lets, "ORDER_MIN"),),
    "SLOTS": ((_lets, "SLOTS"),),
    "STATUS_REFRESH": ((_lets, "STATUS_REFRESH"),),
    "WIDGET_REFRESH": ((_lets, "WIDGET_REFRESH"),),
    "WidgetAction": ((_lets, "WidgetAction"),),
    "_NavData": ((_lets, "_NavData"),),
    "_UNSAFE": ((_shapes, "_UNSAFE"),),
    "_https_problem": ((_shapes, "_https_problem"),),
    "_one_line": ((_items, "_one_line"),),
    "_source": ((_lets, "_source"),),
    "available_timezones": ((_shapes, "available_timezones"),),
    "host_of": ((_shapes, "host_of"),),
    "link_problem": ((_shapes, "link_problem"),),
    "refresh_problem": ((_lets, "refresh_problem"),),
    "urlsplit": ((_shapes, "urlsplit"),),
}

keep_patch_points(__name__)
