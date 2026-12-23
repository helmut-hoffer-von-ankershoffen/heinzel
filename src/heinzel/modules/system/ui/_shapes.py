"""What a contribution's view must return: the shapes `system.ui` checks a result against before the app gets it."""

from typing import Annotated, Any

from pydantic import Field, TypeAdapter

from heinzel import StatusItem, WidgetView, WidgetViews
from heinzel.kernel import Badge, Widget

ITEM = TypeAdapter(StatusItem | None)
VIEW_ID: TypeAdapter[str] = TypeAdapter(Annotated[str, WidgetView.model_fields["id"]])
BADGE: TypeAdapter[Any] = TypeAdapter(Badge | None)
_WIDGET: TypeAdapter[Any] = TypeAdapter(Widget | None)
_VIEWS: TypeAdapter[Any] = TypeAdapter(WidgetViews)
_COUNT: TypeAdapter[int] = TypeAdapter(Annotated[int, Field(strict=True, ge=0)])


def widget_shape(value: object) -> Any:  # noqa: ANN401 - a Widget, WidgetViews or None
    """Check a widget view's result against the shape it means, so a problem names that shape's fields alone."""
    several = isinstance(value, dict) and "views" in value
    return (_VIEWS if several else _WIDGET).validate_python(value)


def count_shape(value: object) -> int | None:
    """How many things wait: nothing, or a whole number from 0."""
    return None if value is None else _COUNT.validate_python(value)
