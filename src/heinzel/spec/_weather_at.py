"""What a weather plugin tells about any point, not only the one it shows (ADR 0264).

`ThemeSignals` is the weather of one place, the one its person looks at. A rule asks about each place the person named:
“below zero at home or at work”. A plugin that can answer registers its own subclass (`module.service(WeatherAt, …)`).
It hears a point rounded to one decimal, some ten kilometres, and never whose it is or what it is called.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pydantic import ConfigDict, Field

from heinzel.spec._look_signals import Weather
from heinzel.spec._model import BaseModel


class PointWeather(BaseModel):
    """The weather at one point now."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    weather: Weather | None = Field(default=None, description="The kind of weather; none when it is not known.")
    temperature: float | None = Field(default=None, description="Degrees Celsius outside; none when not known.")


class WeatherAt:
    """Tells the weather at any point. A plugin with a weather source provides it."""

    def at(self, latitude: float, longitude: float) -> PointWeather:
        """The weather there now; hz asks for one point once in a quarter of an hour at most.

        Raises:
            NotImplementedError: Here; the plugin says it.
        """
        raise NotImplementedError


__all__ = ["PointWeather", "WeatherAt"]
