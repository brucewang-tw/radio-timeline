"use client";

import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  forwardRef,
} from "react";
import { audioUrl } from "../lib/api";

export type PlayRequest = {
  recordingId: string;
  startMs: number;
  endMs: number;
  segmentId: string;
};

export type PlayerHandle = {
  playSegment: (req: PlayRequest) => void;
  stop: () => void;
};

export type PlayerProps = {
  /** 目前播放中的 segment id；null 表示未播。 */
  activeSegmentId: string | null;
  onActiveChange: (segmentId: string | null) => void;
};

/**
 * 點句播放器（F-006／TK-22／Q-13）。
 * HTML5 Audio；controlsList=nodownload；從 start_ms 播到 end_ms 即停。
 */
const Player = forwardRef<PlayerHandle, PlayerProps>(function Player(
  { activeSegmentId, onActiveChange },
  ref,
) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const stopAtRef = useRef<number | null>(null);
  const activeRef = useRef<string | null>(null);
  const rafRef = useRef<number | null>(null);

  const clearWatch = useCallback(() => {
    if (rafRef.current != null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
  }, []);

  const stop = useCallback(() => {
    clearWatch();
    const a = audioRef.current;
    if (a) {
      a.pause();
    }
    stopAtRef.current = null;
    activeRef.current = null;
    onActiveChange(null);
  }, [clearWatch, onActiveChange]);

  const watch = useCallback(() => {
    const a = audioRef.current;
    const stopAt = stopAtRef.current;
    if (!a || stopAt == null) return;
    if (a.currentTime * 1000 >= stopAt - 15) {
      a.pause();
      // snap near end for determinism
      try {
        a.currentTime = stopAt / 1000;
      } catch {
        /* ignore */
      }
      stopAtRef.current = null;
      activeRef.current = null;
      onActiveChange(null);
      clearWatch();
      return;
    }
    rafRef.current = requestAnimationFrame(watch);
  }, [clearWatch, onActiveChange]);

  const playSegment = useCallback(
    (req: PlayRequest) => {
      const a = audioRef.current;
      if (!a) return;
      clearWatch();
      const src = audioUrl(req.recordingId);
      const startSec = Math.max(req.startMs, 0) / 1000;
      const endSec = Math.max(req.endMs, req.startMs) / 1000;
      stopAtRef.current = endSec * 1000;
      activeRef.current = req.segmentId;
      onActiveChange(req.segmentId);

      const startPlayback = () => {
        try {
          a.currentTime = startSec;
        } catch {
          /* some browsers need loadedmetadata first */
        }
        const p = a.play();
        if (p && typeof p.then === "function") {
          p.then(() => {
            rafRef.current = requestAnimationFrame(watch);
          }).catch(() => {
            // Autoplay / headless may reject; leave state for diagnostics.
            onActiveChange(activeRef.current);
          });
        } else {
          rafRef.current = requestAnimationFrame(watch);
        }
      };

      if (a.getAttribute("data-recording-id") !== req.recordingId) {
        a.setAttribute("data-recording-id", req.recordingId);
        a.src = src;
        const onMeta = () => {
          a.removeEventListener("loadedmetadata", onMeta);
          startPlayback();
        };
        a.addEventListener("loadedmetadata", onMeta);
        a.load();
      } else {
        startPlayback();
      }
    },
    [clearWatch, onActiveChange, watch],
  );

  useImperativeHandle(ref, () => ({ playSegment, stop }), [playSegment, stop]);

  useEffect(() => {
    const a = audioRef.current;
    if (!a) return;
    const onEnded = () => stop();
    a.addEventListener("ended", onEnded);
    return () => {
      a.removeEventListener("ended", onEnded);
      clearWatch();
    };
  }, [clearWatch, stop]);

  // keep prop in sync if parent clears
  useEffect(() => {
    if (activeSegmentId == null && activeRef.current != null) {
      // parent cleared — already handled by stop usually
    }
  }, [activeSegmentId]);

  return (
    <div className="player" data-testid="player">
      <audio
        ref={audioRef}
        controls
        controlsList="nodownload noplaybackrate"
        preload="metadata"
        data-testid="audio-element"
      >
        您的瀏覽器不支援音訊播放。
      </audio>
      <p className="meta" data-testid="player-hint">
        {activeSegmentId
          ? "播放中：點選的句子會高亮，播完該句即停"
          : "點選逐字稿句子以播放對應音訊"}
      </p>
    </div>
  );
});

export default Player;
