// The sound's controls (ADR 0058): one visible speaker beside the light/dark toggle opens the soundscape picker; the
// picker also has Play/Pause and stays open while a soundscape is picked (it plays at once), and Settings → General exposes the same choices.
import { Check, PanelLeftOpen, Pause, Play, Settings2, Volume, Volume2, VolumeX } from "lucide-react";
import { type ReactNode, type RefObject, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { SchemaSoundList, SchemaSoundscapeView } from "@/api/client";
import { useThemes } from "@/api/queries";
import { PaneAction, PaneActions, PaneTitle } from "@/components/PaneActions";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { Switch } from "@/layout/SettingControls";
import { isIOS } from "@/lib/browser";
import { useOverlayTarget } from "@/lib/overlayTarget";
import { placePopover, popoverHeight } from "@/lib/placement";
import { cn } from "@/lib/utils";
import { viewportBounds, watchViewport } from "@/lib/viewport";
import { ALBUM_TITLE, albumAction, nativeAlbum, useAlbum } from "./album";
import { setDocked, useDockPref, useDockSlot } from "./dock";
import { effective, isProgramme, pendingResume, useSetSound, useSoundSetting, useSoundscapes } from "./queries";
import { inDesktop } from "./StreamPlayer";
import { play, selectAlbum, toggle, useSound } from "./store";

const LONG_PRESS_MS = 500;
const VOLUME_DEBOUNCE_MS = 400;

/** What a soundscape is, under its title: where a stream plays from, a layer's attribution. */
function detail(soundscape: SchemaSoundscapeView): string | null {
  const [first] = soundscape.tracks ?? [];
  if (first) {
    const tracks = soundscape.tracks ?? [];
    return [
      t("sound.playsFrom", { host: new URL(first.url).hostname }),
      tracks.length === 1
        ? t("sound.oneTrack")
        : t("sound.trackCount", {
            count: tracks.length,
            minutes: Math.max(1, Math.round(tracks.reduce((total, track) => total + track.duration_seconds, 0) / 60)),
          }),
    ].join(" · ");
  }
  if (soundscape.stream)
    return t("sound.playsFrom", {
      host: soundscape.stream.provider === "youtube" ? "YouTube" : soundscape.stream.provider,
    });
  const credits = [
    ...new Set(
      [...(soundscape.layers ?? []), ...(soundscape.earcons ?? [])].map((asset) => asset.attribution).filter(Boolean),
    ),
  ];
  return credits.length ? t("sound.credits", { credits: credits.join(", ") }) : null;
}

/**
 * Claude FM and the plugins' soundscapes, the configured one checked, as a group of radios. Picking one plays it at
 * once (switching from what plays). The native album hands over to the player when picked.
 */
export function SoundChoices({ list, onActivate }: Readonly<{ list: SchemaSoundList; onActivate?: () => void }>) {
  const choose = useSetSound();
  const sound = useSound();
  const themes = useThemes().data?.themes ?? [];
  return (
    <div role="radiogroup" aria-label={t("sound.title")} className="flex flex-col gap-0.5">
      {list.soundscapes
        .filter((soundscape) => soundscape.kind !== "off")
        .map((soundscape) => {
          const checked = !sound.albumSelected && soundscape.name === list.effective;
          const themeTitles = themes
            .filter(
              (theme) =>
                theme.plugin === soundscape.plugin &&
                theme.plugin !== null &&
                soundscape.pairs_with?.includes(theme.name),
            )
            .map((theme) => theme.title);
          const origin =
            soundscape.kind === "off"
              ? null
              : soundscape.plugin === "heinzel"
                ? t("sound.builtIn")
                : themeTitles.length
                  ? t("sound.fromTheme", { theme: themeTitles.join(", ") })
                  : soundscape.plugin
                    ? t("sound.fromPlugin", { plugin: soundscape.plugin })
                    : null;
          const about = [origin, detail(soundscape)].filter(Boolean).join(" · ");
          return (
            // biome-ignore lint/a11y/useSemanticElements: a list of choices, announced as the radios of its group
            <button
              key={soundscape.name}
              type="button"
              role="radio"
              aria-checked={checked}
              aria-busy={choose.isPending || undefined}
              onClick={() => {
                // Not disabled while saving: a disabled button would take the keyboard focus out of the picker.
                if (choose.isPending) return;
                if (sound.albumSelected && soundscape.name === list.effective) play(soundscape.name);
                else if (!checked || list.follow_theme) choose.pick(soundscape.name);
                else if (!sound.playing) play(soundscape.name);
                onActivate?.();
              }}
              className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-ui hover:bg-accent aria-busy:opacity-50"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate">{soundscape.title}</span>
                {about && <span className="block truncate text-xs text-muted-foreground">{about}</span>}
              </span>
              <Check aria-hidden className={cn("size-4 shrink-0", !checked && "invisible")} />
            </button>
          );
        })}
      {nativeAlbum() && (
        <Button
          type="button"
          variant="ghost"
          role="radio"
          aria-checked={sound.albumSelected}
          onClick={() => {
            setDocked(true);
            selectAlbum();
            void albumAction("play");
            onActivate?.();
          }}
          className="h-auto w-full justify-start gap-2 rounded-lg px-2.5 py-1.5 text-left text-ui font-normal hover:bg-accent"
        >
          <span className="min-w-0 flex-1">
            <span className="block truncate">{ALBUM_TITLE}</span>
            <span className="block text-xs text-muted-foreground">Latent Heinzels</span>
          </span>
          <Check aria-hidden className={cn("size-4 shrink-0", !sound.albumSelected && "invisible")} />
        </Button>
      )}
    </div>
  );
}

/** The volume, saved to `[system.sound] volume` once the slider rests; the sound follows it at once. */
function VolumeSlider({ list }: { list: SchemaSoundList }) {
  const setting = useSoundSetting();
  const sound = useSound();
  const album = useAlbum();
  const hostVolume = album?.volume ?? album?.gain ?? 1;
  const volume = sound.albumSelected ? Math.round(hostVolume * 100) : list.volume;
  const [value, setValue] = useState(volume);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => {
    if (sound.albumSelected) clearTimeout(timer.current);
    setValue(volume);
  }, [volume, sound.albumSelected]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const id = useId();
  const current = effective(list);
  if (!sound.albumSelected && isIOS() && isProgramme(current)) {
    const words = current?.tracks?.length ? "sound.deviceVolumeTracks" : "sound.deviceVolume";
    return <p className="px-2.5 py-1.5 text-ui-sm text-muted-foreground">{t(words)}</p>;
  }
  return (
    <div className="flex items-center gap-3 px-2.5 py-1.5">
      <label htmlFor={id} className="text-ui-sm text-muted-foreground">
        {t("sound.volume")}
      </label>
      <input
        id={id}
        type="range"
        min={0}
        max={100}
        step={5}
        value={value}
        onKeyDown={(event) => {
          if (!sound.albumSelected) return;
          const next =
            event.key === "Home"
              ? 0
              : event.key === "End"
                ? 100
                : event.key === "ArrowLeft" || event.key === "ArrowDown"
                  ? Math.max(0, value - 5)
                  : event.key === "ArrowRight" || event.key === "ArrowUp"
                    ? Math.min(100, value + 5)
                    : null;
          if (next === null) return;
          event.preventDefault();
          setValue(next);
          void albumAction("volume", { gain: next / 100 });
        }}
        onChange={(event) => {
          const next = Number(event.target.value);
          setValue(next);
          clearTimeout(timer.current);
          if (sound.albumSelected) void albumAction("volume", { gain: Math.max(0, Math.min(1, next / 100)) });
          else timer.current = setTimeout(() => setting.save("volume", next), VOLUME_DEBOUNCE_MS);
        }}
        className="flex-1 accent-(--color-primary)"
      />
    </div>
  );
}

/** One on/off setting of `[system.sound]` with its label. */
function Toggle({
  list,
  field,
  label,
}: {
  list: SchemaSoundList;
  field: "follow_theme" | "mute_in_meetings" | "duck_while_typing";
  label: string;
}) {
  const setting = useSoundSetting();
  const id = useId();
  const on = list[field];
  if (field === "duck_while_typing" && isIOS() && isProgramme(effective(list))) return null;
  return (
    <div className="flex items-center gap-3 px-2.5 py-1.5">
      <label htmlFor={id} className="flex-1 text-ui">
        {label}
      </label>
      <Switch id={id} on={on} disabled={setting.isPending} onToggle={() => setting.save(field, !on)} />
    </div>
  );
}

/** The popover, in the page's body so nothing stacks over it, above the mini-player, and always inside the window. */
function Popover({
  anchor,
  side,
  dialog,
  children,
}: {
  anchor: RefObject<HTMLElement | null>;
  side: "above" | "right";
  dialog: RefObject<HTMLDivElement | null>;
  children: ReactNode;
}) {
  const [at, setAt] = useState<{ left: number; top: number; maxHeight: number } | null>(null);
  const overlayTarget = useOverlayTarget();
  useLayoutEffect(() => {
    const place = () => {
      const target = anchor.current?.getBoundingClientRect();
      const box = dialog.current?.getBoundingClientRect();
      if (!target || !box) return;
      const maxHeight = side === "above" ? popoverHeight(target) : Math.max(1, viewportBounds().height - 16);
      setAt({
        ...placePopover(target, { width: box.width, height: Math.min(box.height, maxHeight) }, side),
        maxHeight,
      });
    };
    place();
    const unwatchViewport = watchViewport(place);
    return () => unwatchViewport();
  }, [anchor, dialog, side]);
  return createPortal(
    <div
      ref={dialog}
      role="dialog"
      aria-label={t("sound.title")}
      style={at ? { left: at.left, top: at.top } : { left: 0, top: 0, visibility: "hidden" }}
      className="viewport-popover fixed z-(--layer-popover) max-h-[calc(var(--hz-viewport-height,100dvh)-1rem)] w-72 max-w-[calc(var(--hz-viewport-width,100vw)-1rem)] overflow-y-auto rounded-xl border border-border bg-popover p-1.5 shadow-xl"
    >
      {children}
    </div>,
    overlayTarget(),
  );
}

/** The speaker button and its popover, beside the light/dark toggle; `compact` in the collapsed rail. */
export function SoundButton({ compact = false, closeNavigation }: { compact?: boolean; closeNavigation?: () => void }) {
  const { docked } = useDockPref();
  const slot = useDockSlot();
  const desktop = !isIOS() && (inDesktop() || nativeAlbum());
  const [options, setOptions] = useState(false);
  const list = useSoundscapes();
  const sound = useSound();
  const album = useAlbum();
  const playing = sound.albumSelected ? Boolean(album?.playing) : sound.playing;
  // After a pick that reloaded the page the picker is open again, with the pick playing.
  const [open, setOpen] = useState(() => pendingResume() !== null);
  const ref = useRef<HTMLDivElement>(null);
  const dialog = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const press = useRef<ReturnType<typeof setTimeout>>(undefined);
  const pressed = useRef(false);
  const current = effective(list.data);
  const settingsTarget = useSettingsTarget("hz");
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      const target = event.target as Node;
      if (!ref.current?.contains(target) && !dialog.current?.contains(target)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      opener.current?.focus();
    };
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);
  const advancing = !sound.albumSelected || (album?.advancing ?? playing);
  const audible =
    advancing &&
    playing &&
    (!sound.albumSelected || (!album?.muted && (album?.effectiveGain ?? album?.volume ?? album?.gain ?? 1) > 0));
  const label = sound.albumSelected
    ? `${t("sound.choose")} · ${playing ? "Playing" : "Paused"}${playing && (album?.muted || (album?.volume ?? album?.gain) === 0) ? " · Muted" : ""}`
    : t("sound.choose");
  const size = compact ? "size-7" : "size-9";
  const finishSelection = () => {
    setOpen(false);
    if (closeNavigation) closeNavigation();
    else opener.current?.focus();
  };
  const choices = list.data ? (
    <section
      ref={dialog}
      aria-label={t("sound.title")}
      className="min-w-0 rounded-xl border border-border bg-popover p-1.5"
    >
      <PaneTitle>{t("sound.title")}</PaneTitle>
      <SoundChoices list={list.data} onActivate={finishSelection} />
      <Notes list={list.data} />
      <VolumeSlider list={list.data} />
      <Toggle list={list.data} field="duck_while_typing" label={t("sound.duckWhileTyping")} />
      <Toggle list={list.data} field="follow_theme" label={t("sound.followTheme")} />
      <Toggle list={list.data} field="mute_in_meetings" label={t("sound.muteInMeetings")} />
      <PaneAction icon={Settings2} to={settingsTarget} onClick={() => setOpen(false)}>
        {t("sound.more")}
      </PaneAction>
      {!sound.albumSelected && (
        <PaneAction icon={sound.playing ? Pause : Play} disabled={!current} onClick={() => toggle(current?.name)}>
          {current ? t(sound.playing ? "sound.pause" : "sound.play", { title: current.title }) : t("sound.choose")}
        </PaneAction>
      )}
    </section>
  ) : null;
  return (
    <div ref={ref} className={cn("relative flex items-center", compact && "flex-col")}>
      {desktop && !options && open && slot && createPortal(choices, slot)}
      {(!desktop || options) && open && list.data && (
        <Popover anchor={ref} side={compact ? "right" : "above"} dialog={dialog}>
          <PaneTitle>{t("sound.title")}</PaneTitle>
          <SoundChoices list={list.data} onActivate={finishSelection} />
          <Notes list={list.data} />
          <hr className="mx-2 my-1 border-border" />
          <VolumeSlider list={list.data} />
          <Toggle list={list.data} field="duck_while_typing" label={t("sound.duckWhileTyping")} />
          <Toggle list={list.data} field="follow_theme" label={t("sound.followTheme")} />
          <Toggle list={list.data} field="mute_in_meetings" label={t("sound.muteInMeetings")} />
          {sound.problem && <p className="px-2.5 py-1 text-ui-sm text-bad">{sound.problem}</p>}
          <PaneActions>
            {!sound.albumSelected && (
              <PaneAction
                key="play"
                icon={sound.playing ? Pause : Play}
                disabled={!current}
                onClick={() => toggle(current?.name)}
              >
                {current
                  ? sound.playing
                    ? t("sound.pause", { title: current.title })
                    : t("sound.play", { title: current.title })
                  : t("sound.choose")}
              </PaneAction>
            )}
            {closeNavigation && docked && isProgramme(current) && sound.started && (
              <PaneAction
                key="pop-out"
                icon={PanelLeftOpen}
                onClick={() => {
                  setDocked(false);
                  closeNavigation();
                }}
              >
                {t("sound.popOut")}
              </PaneAction>
            )}
            <PaneAction key="more" icon={Settings2} to={settingsTarget} onClick={() => setOpen(false)}>
              {t("sound.more")}
            </PaneAction>
          </PaneActions>
        </Popover>
      )}
      {compact && (sound.albumSelected || current) && (
        <PaneAction
          ghost
          icon={playing ? Pause : Play}
          className="text-icon"
          onClick={() => {
            if (sound.albumSelected) void albumAction("toggle");
            else toggle(current?.name);
          }}
        >
          {t(playing ? "sound.pause" : "sound.play", {
            title: sound.albumSelected ? ALBUM_TITLE : (current?.title ?? ""),
          })}
        </PaneAction>
      )}
      <button
        ref={opener}
        type="button"
        onClick={() => {
          if (pressed.current) {
            pressed.current = false; // the long press opened the options: this click doesn't also play
            return;
          }
          setOptions(false);
          if (desktop) setDocked(true);
          setOpen((value) => !value);
        }}
        onContextMenu={(event) => {
          event.preventDefault();
          setOptions(true);
          setOpen(true);
        }}
        onKeyDown={(event) => {
          if (event.key !== "ArrowDown") return;
          event.preventDefault();
          setOptions(true);
          setOpen(true);
        }}
        onPointerDown={() => {
          clearTimeout(press.current);
          pressed.current = false;
          press.current = setTimeout(() => {
            pressed.current = true;
            setOptions(true);
            setOpen(true);
          }, LONG_PRESS_MS);
        }}
        onPointerUp={() => clearTimeout(press.current)}
        onPointerLeave={() => clearTimeout(press.current)}
        aria-haspopup={desktop ? undefined : "dialog"}
        aria-expanded={open}
        aria-keyshortcuts="ArrowDown"
        aria-description={t("sound.optionsKeyboardHelp")}
        aria-label={label}
        title={label}
        className={cn(
          "flex items-center justify-center rounded-lg text-icon transition-colors hover:bg-accent/70 [&_svg]:size-(--icon) [&_svg]:stroke-[1.75]",
          size,
        )}
      >
        {audible ? (
          <Volume2 aria-hidden />
        ) : sound.albumSelected || current ? (
          <VolumeX aria-hidden />
        ) : (
          <Volume aria-hidden />
        )}
      </button>
    </div>
  );
}

/** Why what plays isn't what is picked: the list's note, or the theme's own soundscape. */
function Notes({ list }: { list: SchemaSoundList }) {
  const current = effective(list);
  const following = current && current.name !== list.selected;
  return (
    <>
      {list.note && !following && <p className="mt-1 px-2.5 text-ui-sm text-warn">{list.note}</p>}
      {following && (
        <p className="mt-1 px-2.5 text-ui-sm text-muted-foreground">{t("sound.following", { title: current.title })}</p>
      )}
    </>
  );
}

/** Settings → General: the full Sound picker with every option, from the same data as the popover. */
export function SoundSettings() {
  const list = useSoundscapes();
  if (!list.data) return null;
  return (
    <section aria-labelledby="sound-settings">
      <h3 id="sound-settings" className="mb-1 text-ui font-medium">
        {t("sound.title")}
      </h3>
      <p className="mb-2 text-sm text-muted-foreground">{t("sound.help")}</p>
      <SoundChoices list={list.data} />
      <Notes list={list.data} />
      <hr className="my-2 border-border/70" />
      <VolumeSlider list={list.data} />
      <Toggle list={list.data} field="follow_theme" label={t("sound.followTheme")} />
      <Toggle list={list.data} field="mute_in_meetings" label={t("sound.muteInMeetings")} />
      <Toggle list={list.data} field="duck_while_typing" label={t("sound.duckWhileTyping")} />
    </section>
  );
}
