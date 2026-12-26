import { useCallback, useEffect, useRef, useState } from 'react';
import {
  concatFloat32,
  encodeMonoWav,
  getAudioContextCtor,
  measureEnergy,
  resampleLinear,
  TARGET_WAV_SR,
} from './useAudioRecorder';

export interface HandsFreeVoiceOptions {
  selectedDeviceId?: string;
  isBusy: boolean;
  onUtterance: (file: File, previewUrl: string) => void;
}

export interface HandsFreeVoiceState {
  isEnabled: boolean;
  isSpeaking: boolean;
  audioLevel: number;
  error: string | null;
  enable: () => Promise<void>;
  disable: () => void;
  toggle: () => Promise<void>;
  clearError: () => void;
}

const PRE_ROLL_CHUNKS = 5; // ~420ms at 4096 samples / 48 kHz so quiet first words aren't clipped
const SILENCE_END_MS = 1600; // Wait 1.6s of quiet after speech so slow pauses aren't cut in half
const MIN_SPEECH_MS = 550;
const TRIGGER_CONSEC_FRAMES = 2; // Require ~170ms sustained voice so single clicks/taps don't trigger Whisper
const MAX_UTTERANCE_MS = 15000;

/**
 * Always-on hands-free voice command listener (explicit user opt-in, visible browser mic indicator).
 * Uses direct 16 kHz Web Audio PCM capture + adaptive RMS voice activity detection (VAD).
 * Never sends silent audio, never records when disabled, and pauses detection while Whisper runs.
 */
export function useHandsFreeVoice({
  selectedDeviceId,
  isBusy,
  onUtterance,
}: HandsFreeVoiceOptions): HandsFreeVoiceState {
  const [isEnabled, setIsEnabled] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [audioLevel, setAudioLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const isBusyRef = useRef(isBusy);
  const onUtteranceRef = useRef(onUtterance);
  useEffect(() => {
    isBusyRef.current = isBusy;
  }, [isBusy]);
  useEffect(() => {
    onUtteranceRef.current = onUtterance;
  }, [onUtterance]);

  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const sourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const muteGainRef = useRef<GainNode | null>(null);

  const teardown = useCallback(() => {
    if (processorRef.current) {
      processorRef.current.onaudioprocess = null;
      try {
        processorRef.current.disconnect();
      } catch {
        // ignore
      }
      processorRef.current = null;
    }
    if (sourceRef.current) {
      try {
        sourceRef.current.disconnect();
      } catch {
        // ignore
      }
      sourceRef.current = null;
    }
    if (muteGainRef.current) {
      try {
        muteGainRef.current.disconnect();
      } catch {
        // ignore
      }
      muteGainRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    setIsSpeaking(false);
    setAudioLevel(0);
  }, []);

  const disable = useCallback(() => {
    teardown();
    setIsEnabled(false);
  }, [teardown]);

  const enable = useCallback(async () => {
    setError(null);
    const AudioCtx = getAudioContextCtor();
    if (!AudioCtx || !navigator.mediaDevices?.getUserMedia) {
      setError('Hands-free microphone capture is not supported in this browser.');
      return;
    }

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          ...(selectedDeviceId ? { deviceId: { exact: selectedDeviceId } } : {}),
          echoCancellation: true,
          noiseSuppression: true, // Clean laptop fan/AC hum directly on Qualcomm/Windows mic arrays
          autoGainControl: true,
          channelCount: 1,
        },
      });
    } catch (err) {
      const domErr = err as DOMException;
      if (domErr?.name === 'OverconstrainedError' || domErr?.name === 'NotFoundError') {
        try {
          stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } catch (retryErr) {
          const re = retryErr as DOMException;
          setError(`Could not open microphone: ${re?.message || 'No working microphone found.'}`);
          return;
        }
      } else if (domErr?.name === 'NotAllowedError' || domErr?.name === 'PermissionDeniedError') {
        setError('Microphone permission denied. Allow mic access in browser settings to use Always-On Mic.');
        return;
      } else {
        setError(`Could not start Always-On Mic: ${domErr?.message || 'Unknown error'}`);
        return;
      }
    }

    try {
      const ctx = new AudioCtx();
      if (ctx.state === 'suspended') {
        await ctx.resume();
      }
      const srcRate = ctx.sampleRate;
      const src = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);
      const muteGain = ctx.createGain();
      muteGain.gain.value = 0;

      streamRef.current = stream;
      audioCtxRef.current = ctx;
      sourceRef.current = src;
      processorRef.current = processor;
      muteGainRef.current = muteGain;

      let noiseFloor = 0.004;
      let preRoll: Float32Array[] = [];
      let utteranceChunks: Float32Array[] = [];
      let inSpeech = false;
      let speechStartTs = 0;
      let lastVoiceTs = 0;
      let loudFrames = 0;

      const emitUtterance = () => {
        const chunks = utteranceChunks;
        utteranceChunks = [];
        inSpeech = false;
        setIsSpeaking(false);
        if (chunks.length === 0) return;

        const merged = concatFloat32(chunks);
        const resampled = resampleLinear(merged, srcRate, TARGET_WAV_SR);
        const { rms, peak } = measureEnergy(resampled);
        // Ignore pure dead air / single transient mic clicks
        if (resampled.length < Math.floor(TARGET_WAV_SR * 0.4) || (rms < 0.0018 && peak < 0.012)) {
          return;
        }
        const wavBlob = encodeMonoWav(resampled, TARGET_WAV_SR);
        const file = new File([wavBlob], `handsfree-${Date.now()}.wav`, { type: 'audio/wav' });
        const previewUrl = URL.createObjectURL(wavBlob);
        onUtteranceRef.current(file, previewUrl);
      };

      processor.onaudioprocess = (ev) => {
        const input = ev.inputBuffer.getChannelData(0);
        const copy = new Float32Array(input.length);
        copy.set(input);

        let sumSq = 0;
        for (let i = 0; i < copy.length; i += 1) {
          sumSq += copy[i] * copy[i];
        }
        const rms = Math.sqrt(sumSq / copy.length);
        setAudioLevel(Math.min(1, rms * 6.0));

        // Do not trigger new utterances while Whisper is still processing the previous one
        if (isBusyRef.current) {
          utteranceChunks = [];
          preRoll = [];
          if (inSpeech) {
            inSpeech = false;
            setIsSpeaking(false);
          }
          return;
        }

        const now = Date.now();
        const triggerThresh = Math.max(0.016, noiseFloor * 3.1);
        const keepThresh = Math.max(0.009, noiseFloor * 2.0);

        if (!inSpeech) {
          // Track ambient noise floor smoothly while quiet
          noiseFloor = noiseFloor * 0.94 + Math.min(rms, 0.03) * 0.06;
          preRoll.push(copy);
          if (preRoll.length > PRE_ROLL_CHUNKS) preRoll.shift();

          if (rms >= triggerThresh) {
            loudFrames += 1;
            if (loudFrames >= TRIGGER_CONSEC_FRAMES) {
              inSpeech = true;
              speechStartTs = now;
              lastVoiceTs = now;
              utteranceChunks = [...preRoll];
              preRoll = [];
              loudFrames = 0;
              setIsSpeaking(true);
            }
          } else {
            loudFrames = 0;
          }
        } else {
          utteranceChunks.push(copy);
          if (rms >= keepThresh) {
            lastVoiceTs = now;
          }
          const speechDur = now - speechStartTs;
          const silenceDur = now - lastVoiceTs;
          if (speechDur >= MAX_UTTERANCE_MS || (silenceDur >= SILENCE_END_MS && speechDur >= MIN_SPEECH_MS)) {
            emitUtterance();
          } else if (silenceDur >= SILENCE_END_MS && speechDur < MIN_SPEECH_MS) {
            // Brief cough/click — discard cleanly
            utteranceChunks = [];
            inSpeech = false;
            setIsSpeaking(false);
          }
        }
      };

      src.connect(processor);
      processor.connect(muteGain);
      muteGain.connect(ctx.destination);
      setIsEnabled(true);
    } catch (err) {
      teardown();
      setError(`Could not initialize hands-free audio graph: ${String(err)}`);
    }
  }, [selectedDeviceId, teardown]);

  const toggle = useCallback(async () => {
    if (isEnabled) {
      disable();
    } else {
      await enable();
    }
  }, [disable, enable, isEnabled]);

  useEffect(() => {
    return () => {
      teardown();
    };
  }, [teardown]);

  return {
    isEnabled,
    isSpeaking,
    audioLevel,
    error,
    enable,
    disable,
    toggle,
    clearError: () => setError(null),
  };
}
