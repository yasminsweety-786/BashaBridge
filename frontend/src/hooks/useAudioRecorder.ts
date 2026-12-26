import { useCallback, useEffect, useRef, useState } from 'react';

export interface MicDevice {
  deviceId: string;
  label: string;
}

export interface RecorderDiagnostics {
  captureMethod: 'webaudio_pcm' | 'mediarecorder' | 'upload' | null;
  deviceLabel: string | null;
  sampleRateHz: number | null;
  rms: number | null;
  peak: number | null;
  isSilentWarning: boolean;
  byteSize: number | null;
}

export interface RecorderState {
  isSupported: boolean;
  isRecording: boolean;
  isConverting: boolean;
  durationSec: number;
  audioLevel: number;
  peakLevel: number;
  audioUrl: string | null;
  audioFile: File | null;
  originalMimeType: string | null;
  permissionState: 'idle' | 'granted' | 'denied';
  error: string | null;
  devices: MicDevice[];
  selectedDeviceId: string;
  setSelectedDeviceId: (id: string) => void;
  refreshDevices: () => Promise<void>;
  diagnostics: RecorderDiagnostics;
  startRecording: () => Promise<void>;
  stopRecording: () => void;
  resetRecording: () => void;
  setUploadedFile: (file: File | null) => void;
  clearError: () => void;
}

export const TARGET_WAV_SR = 16000;

export function encodeMonoWav(samples: Float32Array, sampleRate: number): Blob {
  const numSamples = samples.length;
  const buffer = new ArrayBuffer(44 + numSamples * 2);
  const view = new DataView(buffer);

  const writeString = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeString(0, 'RIFF');
  view.setUint32(4, 36 + numSamples * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // PCM format
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // Byte rate
  view.setUint16(32, 2, true); // Block align
  view.setUint16(34, 16, true); // Bits per sample
  writeString(36, 'data');
  view.setUint32(40, numSamples * 2, true);

  let offset = 44;
  for (let i = 0; i < numSamples; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    offset += 2;
  }
  return new Blob([buffer], { type: 'audio/wav' });
}

export function resampleLinear(input: Float32Array, srcRate: number, dstRate: number): Float32Array {
  if (srcRate === dstRate || input.length === 0) return input;
  const ratio = srcRate / dstRate;
  const outLength = Math.max(1, Math.round(input.length / ratio));
  const out = new Float32Array(outLength);
  for (let i = 0; i < outLength; i += 1) {
    const pos = i * ratio;
    const idx = Math.floor(pos);
    const frac = pos - idx;
    const s0 = input[Math.min(idx, input.length - 1)];
    const s1 = input[Math.min(idx + 1, input.length - 1)];
    out[i] = s0 + (s1 - s0) * frac;
  }
  return out;
}

export function measureEnergy(samples: Float32Array): { rms: number; peak: number } {
  if (samples.length === 0) return { rms: 0, peak: 0 };
  let sumSq = 0;
  let peak = 0;
  // Remove DC offset before measuring
  let mean = 0;
  for (let i = 0; i < samples.length; i += 1) mean += samples[i];
  mean /= samples.length;

  for (let i = 0; i < samples.length; i += 1) {
    const v = samples[i] - mean;
    sumSq += v * v;
    const av = Math.abs(v);
    if (av > peak) peak = av;
  }
  return { rms: Math.sqrt(sumSq / samples.length), peak };
}

export function concatFloat32(chunks: Float32Array[]): Float32Array {
  let total = 0;
  for (const c of chunks) total += c.length;
  const merged = new Float32Array(total);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }
  return merged;
}

const EMPTY_DIAGNOSTICS: RecorderDiagnostics = {
  captureMethod: null,
  deviceLabel: null,
  sampleRateHz: null,
  rms: null,
  peak: null,
  isSilentWarning: false,
  byteSize: null,
};

export function getAudioContextCtor(): typeof AudioContext | null {
  if (typeof window === 'undefined') return null;
  return (
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext ||
    null
  );
}

async function convertBlobTo16kMonoWav(blob: Blob): Promise<{ file: File; rms: number; peak: number } | null> {
  const AudioCtx = getAudioContextCtor();
  if (!AudioCtx) return null;

  const ctx = new AudioCtx();
  try {
    const arrayBuffer = await blob.arrayBuffer();
    const audioBuffer = await ctx.decodeAudioData(arrayBuffer);
    const ch0 = audioBuffer.getChannelData(0);
    // Mix down stereo -> mono if needed
    let mono = ch0;
    if (audioBuffer.numberOfChannels > 1) {
      mono = new Float32Array(ch0.length);
      for (let c = 0; c < audioBuffer.numberOfChannels; c += 1) {
        const data = audioBuffer.getChannelData(c);
        for (let i = 0; i < ch0.length; i += 1) {
          mono[i] += data[i] / audioBuffer.numberOfChannels;
        }
      }
    }
    const resampled = resampleLinear(mono, audioBuffer.sampleRate, TARGET_WAV_SR);
    const { rms, peak } = measureEnergy(resampled);
    const wavBlob = encodeMonoWav(resampled, TARGET_WAV_SR);
    return {
      file: new File([wavBlob], `recording-${Date.now()}.wav`, { type: 'audio/wav' }),
      rms,
      peak,
    };
  } catch {
    return null;
  } finally {
    await ctx.close().catch(() => undefined);
  }
}

export function useAudioRecorder(): RecorderState {
  const isSupported =
    typeof window !== 'undefined' &&
    typeof navigator !== 'undefined' &&
    Boolean(navigator.mediaDevices?.getUserMedia) &&
    (Boolean(getAudioContextCtor()) || typeof MediaRecorder !== 'undefined');

  const [isRecording, setIsRecording] = useState(false);
  const [isConverting, setIsConverting] = useState(false);
  const [durationSec, setDurationSec] = useState(0);
  const [audioLevel, setAudioLevel] = useState(0);
  const [peakLevel, setPeakLevel] = useState(0);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [originalMimeType, setOriginalMimeType] = useState<string | null>(null);
  const [permissionState, setPermissionState] = useState<'idle' | 'granted' | 'denied'>('idle');
  const [error, setError] = useState<string | null>(null);
  const [devices, setDevices] = useState<MicDevice[]>([]);
  const [selectedDeviceId, setSelectedDeviceId] = useState<string>('');
  const [diagnostics, setDiagnostics] = useState<RecorderDiagnostics>(EMPTY_DIAGNOSTICS);

  // Refs for direct Web Audio PCM capture
  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const sourceNodeRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const processorNodeRef = useRef<ScriptProcessorNode | null>(null);
  const muteGainRef = useRef<GainNode | null>(null);
  const pcmChunksRef = useRef<Float32Array[]>([]);
  const captureRateRef = useRef<number>(48000);
  const captureModeRef = useRef<'webaudio_pcm' | 'mediarecorder' | null>(null);
  const activeDeviceLabelRef = useRef<string | null>(null);

  // Refs for MediaRecorder fallback
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mrChunksRef = useRef<Blob[]>([]);

  const timerRef = useRef<number | null>(null);
  const startTimeRef = useRef<number>(0);

  const revokeUrl = useCallback((url: string | null) => {
    if (url) URL.revokeObjectURL(url);
  }, []);

  const refreshDevices = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    try {
      const list = await navigator.mediaDevices.enumerateDevices();
      const audioInputs = list
        .filter((d) => d.kind === 'audioinput')
        .map((d, idx) => ({
          deviceId: d.deviceId,
          label: d.label || `Microphone ${idx + 1}`,
        }));
      setDevices(audioInputs);
      if (audioInputs.length > 0 && !selectedDeviceId) {
        setSelectedDeviceId(audioInputs[0].deviceId);
      }
    } catch {
      // Ignore enumerateDevices errors on restricted browsers
    }
  }, [selectedDeviceId]);

  useEffect(() => {
    void refreshDevices();
  }, [refreshDevices]);

  const teardownGraph = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (processorNodeRef.current) {
      processorNodeRef.current.onaudioprocess = null;
      try {
        processorNodeRef.current.disconnect();
      } catch {
        // ignore
      }
      processorNodeRef.current = null;
    }
    if (sourceNodeRef.current) {
      try {
        sourceNodeRef.current.disconnect();
      } catch {
        // ignore
      }
      sourceNodeRef.current = null;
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
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (audioCtxRef.current) {
      audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    setAudioLevel(0);
    setPeakLevel(0);
  }, []);

  useEffect(() => {
    return () => {
      teardownGraph();
    };
  }, [teardownGraph]);

  useEffect(() => {
    return () => {
      if (audioUrl) URL.revokeObjectURL(audioUrl);
    };
  }, [audioUrl]);

  const finalizePcmRecording = useCallback(() => {
    const chunks = pcmChunksRef.current;
    pcmChunksRef.current = [];
    const srcRate = captureRateRef.current || 48000;
    const deviceLabel = activeDeviceLabelRef.current;
    teardownGraph();
    setIsRecording(false);

    if (chunks.length === 0) {
      setError('No audio samples were captured from the microphone. Please check your mic connection and try again.');
      return;
    }

    setIsConverting(true);
    try {
      const merged = concatFloat32(chunks);
      if (merged.length < Math.floor(srcRate * 0.2)) {
        setError('Recording was too short. Please hold recording while speaking your full sentence.');
        return;
      }
      const resampled = resampleLinear(merged, srcRate, TARGET_WAV_SR);
      const { rms, peak } = measureEnergy(resampled);
      const wavBlob = encodeMonoWav(resampled, TARGET_WAV_SR);
      const file = new File([wavBlob], `recording-${Date.now()}.wav`, { type: 'audio/wav' });
      const isSilent = rms < 0.002 && peak < 0.012;

      setAudioFile(file);
      setOriginalMimeType('audio/wav');
      setAudioUrl((prev) => {
        revokeUrl(prev);
        return URL.createObjectURL(wavBlob);
      });
      setDiagnostics({
        captureMethod: 'webaudio_pcm',
        deviceLabel,
        sampleRateHz: TARGET_WAV_SR,
        rms: Number(rms.toFixed(5)),
        peak: Number(peak.toFixed(4)),
        isSilentWarning: isSilent,
        byteSize: file.size,
      });

      if (isSilent) {
        setError(
          `Captured audio appears completely silent (RMS=${rms.toFixed(5)}, peak=${peak.toFixed(4)})${
            deviceLabel ? ` from "${deviceLabel}"` : ''
          }. Check that this microphone is not muted, switch to another mic in the selector, or use text input.`
        );
      }
    } finally {
      setIsConverting(false);
    }
  }, [revokeUrl, teardownGraph]);

  const startRecording = useCallback(async () => {
    setError(null);
    if (!isSupported) {
      setError(
        'Microphone recording is not supported in this browser. Please upload a WAV audio file or use text input.'
      );
      return;
    }

    let stream: MediaStream;
    const constraints: MediaStreamConstraints = {
      audio: {
        ...(selectedDeviceId ? { deviceId: { exact: selectedDeviceId } } : {}),
        echoCancellation: true,
        noiseSuppression: false, // Let our Whisper-compatible backend processor handle noise without over-gating quiet mics!
        autoGainControl: true,
        channelCount: 1,
      },
    };

    try {
      stream = await navigator.mediaDevices.getUserMedia(constraints);
      setPermissionState('granted');
      void refreshDevices();
    } catch (err) {
      const domErr = err as DOMException;
      // Retry without exact deviceId if previously selected device was unplugged
      if (selectedDeviceId && (domErr?.name === 'OverconstrainedError' || domErr?.name === 'NotFoundError')) {
        try {
          stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          setPermissionState('granted');
        } catch (retryErr) {
          const re = retryErr as DOMException;
          setError(`Could not access microphone: ${re?.message || 'No working microphone found.'}`);
          return;
        }
      } else if (domErr?.name === 'NotAllowedError' || domErr?.name === 'PermissionDeniedError') {
        setPermissionState('denied');
        setError(
          'Microphone permission was denied. Allow microphone access in your browser site settings (lock icon in the address bar), or use audio upload / text input.'
        );
        return;
      } else if (domErr?.name === 'NotReadableError') {
        setError(
          'Your microphone is currently in use by another application or blocked by Windows Privacy settings.'
        );
        return;
      } else if (domErr?.name === 'NotFoundError') {
        setError('No microphone device was detected. Connect a microphone or upload an audio file.');
        return;
      } else {
        setError(`Could not access microphone: ${domErr?.message || 'Unknown error'}`);
        return;
      }
    }

    const activeTrack = stream.getAudioTracks()[0];
    if (!activeTrack || activeTrack.readyState !== 'live') {
      stream.getTracks().forEach((t) => t.stop());
      setError('Microphone track opened but is not live. Check your audio device settings.');
      return;
    }

    activeDeviceLabelRef.current = activeTrack.label || 'Default Microphone';
    streamRef.current = stream;
    setAudioFile(null);
    setAudioUrl((prev) => {
      revokeUrl(prev);
      return null;
    });
    setDiagnostics(EMPTY_DIAGNOSTICS);
    setDurationSec(0);
    setAudioLevel(0);
    setPeakLevel(0);

    // PRIMARY PATH: Direct Web Audio PCM capture (bypasses WebM/Opus codec/silence bugs completely!)
    const AudioCtx = getAudioContextCtor();
    if (AudioCtx) {
      try {
        const audioCtx = new AudioCtx();
        if (audioCtx.state === 'suspended') {
          await audioCtx.resume();
        }
        audioCtxRef.current = audioCtx;
        captureRateRef.current = audioCtx.sampleRate;
        pcmChunksRef.current = [];

        const src = audioCtx.createMediaStreamSource(stream);
        // ScriptProcessorNode (4096 buffer) works reliably in all desktop browsers & WebViews
        const processor = audioCtx.createScriptProcessor(4096, 1, 1);
        const muteGain = audioCtx.createGain();
        muteGain.gain.value = 0; // Silent output so mic never feeds back through speakers, yet graph keeps pumping!

        sourceNodeRef.current = src;
        processorNodeRef.current = processor;
        muteGainRef.current = muteGain;
        captureModeRef.current = 'webaudio_pcm';

        let runningPeak = 0;
        processor.onaudioprocess = (ev) => {
          const inputData = ev.inputBuffer.getChannelData(0);
          const copy = new Float32Array(inputData.length);
          copy.set(inputData);
          pcmChunksRef.current.push(copy);

          let sumSq = 0;
          let framePeak = 0;
          for (let i = 0; i < copy.length; i += 1) {
            const v = copy[i];
            sumSq += v * v;
            const av = Math.abs(v);
            if (av > framePeak) framePeak = av;
          }
          const rms = Math.sqrt(sumSq / copy.length);
          if (framePeak > runningPeak) runningPeak = framePeak;
          setAudioLevel(Math.min(1, rms * 6.0));
          setPeakLevel(Math.min(1, runningPeak));
        };

        src.connect(processor);
        processor.connect(muteGain);
        muteGain.connect(audioCtx.destination);

        startTimeRef.current = Date.now();
        setIsRecording(true);
        setOriginalMimeType('audio/wav');
        timerRef.current = window.setInterval(() => {
          setDurationSec(Math.floor((Date.now() - startTimeRef.current) / 1000));
        }, 250);
        return;
      } catch {
        // Fall through to MediaRecorder if Web Audio capture failed
        teardownGraph();
        streamRef.current = stream;
      }
    }

    // FALLBACK PATH: MediaRecorder + WAV decode
    if (typeof MediaRecorder === 'undefined') {
      stream.getTracks().forEach((t) => t.stop());
      setError('Neither Web Audio capture nor MediaRecorder is available in this browser.');
      return;
    }

    captureModeRef.current = 'mediarecorder';
    mrChunksRef.current = [];
    const preferredTypes = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'];
    const selectedMime = preferredTypes.find((t) => MediaRecorder.isTypeSupported(t)) || '';
    const recorder = selectedMime
      ? new MediaRecorder(stream, { mimeType: selectedMime })
      : new MediaRecorder(stream);

    mediaRecorderRef.current = recorder;
    setOriginalMimeType(recorder.mimeType || selectedMime || 'audio/webm');

    recorder.ondataavailable = (ev) => {
      if (ev.data && ev.data.size > 0) {
        mrChunksRef.current.push(ev.data);
      }
    };

    recorder.onerror = () => {
      setError('An error occurred during audio recording. Please try again.');
      setIsRecording(false);
      teardownGraph();
    };

    recorder.onstop = async () => {
      const mime = recorder.mimeType || selectedMime || 'audio/webm';
      const deviceLabel = activeDeviceLabelRef.current;
      teardownGraph();
      setIsRecording(false);

      const rawBlob = new Blob(mrChunksRef.current, { type: mime });
      if (rawBlob.size === 0) {
        setError('Recording was empty (0 bytes). Please try speaking again.');
        return;
      }

      setIsConverting(true);
      try {
        const converted = await convertBlobTo16kMonoWav(rawBlob);
        if (converted) {
          const isSilent = converted.rms < 0.002 && converted.peak < 0.012;
          setAudioFile(converted.file);
          setAudioUrl(URL.createObjectURL(converted.file));
          setDiagnostics({
            captureMethod: 'mediarecorder',
            deviceLabel,
            sampleRateHz: TARGET_WAV_SR,
            rms: Number(converted.rms.toFixed(5)),
            peak: Number(converted.peak.toFixed(4)),
            isSilentWarning: isSilent,
            byteSize: converted.file.size,
          });
          if (isSilent) {
            setError(
              `Recorded audio appears silent (RMS=${converted.rms.toFixed(5)}, peak=${converted.peak.toFixed(4)}). Check microphone mute or select a different input device.`
            );
          }
        } else {
          const ext = mime.includes('ogg') ? 'ogg' : mime.includes('mp4') ? 'm4a' : 'webm';
          const fallbackFile = new File([rawBlob], `recording-${Date.now()}.${ext}`, { type: mime });
          setAudioFile(fallbackFile);
          setAudioUrl(URL.createObjectURL(rawBlob));
          setDiagnostics({
            captureMethod: 'mediarecorder',
            deviceLabel,
            sampleRateHz: null,
            rms: null,
            peak: null,
            isSilentWarning: false,
            byteSize: fallbackFile.size,
          });
        }
      } finally {
        setIsConverting(false);
      }
    };

    startTimeRef.current = Date.now();
    setIsRecording(true);
    recorder.start(250);
    timerRef.current = window.setInterval(() => {
      setDurationSec(Math.floor((Date.now() - startTimeRef.current) / 1000));
    }, 250);
  }, [isSupported, refreshDevices, revokeUrl, selectedDeviceId, teardownGraph]);

  const stopRecording = useCallback(() => {
    if (captureModeRef.current === 'webaudio_pcm') {
      finalizePcmRecording();
      return;
    }
    const rec = mediaRecorderRef.current;
    if (rec && rec.state !== 'inactive') {
      rec.stop();
    } else {
      teardownGraph();
      setIsRecording(false);
    }
  }, [finalizePcmRecording, teardownGraph]);

  const resetRecording = useCallback(() => {
    teardownGraph();
    setIsRecording(false);
    setDurationSec(0);
    setError(null);
    setAudioFile(null);
    setOriginalMimeType(null);
    setDiagnostics(EMPTY_DIAGNOSTICS);
    setAudioUrl((prev) => {
      revokeUrl(prev);
      return null;
    });
  }, [revokeUrl, teardownGraph]);

  const setUploadedFile = useCallback(
    (file: File | null) => {
      setError(null);
      setAudioFile(file);
      setOriginalMimeType(file?.type || null);
      setDurationSec(0);
      setDiagnostics(
        file
          ? {
              captureMethod: 'upload',
              deviceLabel: null,
              sampleRateHz: null,
              rms: null,
              peak: null,
              isSilentWarning: false,
              byteSize: file.size,
            }
          : EMPTY_DIAGNOSTICS
      );
      setAudioUrl((prev) => {
        revokeUrl(prev);
        return file ? URL.createObjectURL(file) : null;
      });
    },
    [revokeUrl]
  );

  const clearError = useCallback(() => setError(null), []);

  return {
    isSupported,
    isRecording,
    isConverting,
    durationSec,
    audioLevel,
    peakLevel,
    audioUrl,
    audioFile,
    originalMimeType,
    permissionState,
    error,
    devices,
    selectedDeviceId,
    setSelectedDeviceId,
    refreshDevices,
    diagnostics,
    startRecording,
    stopRecording,
    resetRecording,
    setUploadedFile,
    clearError,
  };
}
