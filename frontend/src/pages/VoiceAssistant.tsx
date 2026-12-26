import React, { useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  Bot,
  CheckCircle2,
  ExternalLink,
  Loader2,
  Mic,
  Plus,
  Radio,
  RefreshCw,
  RotateCcw,
  Send,
  ShoppingBag,
  Square,
  Upload,
  User,
  Volume2,
  Wand2,
  X,
} from 'lucide-react';
import { api, ApiError, getApiBaseUrl } from '../api/client';
import { useAudioRecorder } from '../hooks/useAudioRecorder';
import { useHandsFreeVoice } from '../hooks/useHandsFreeVoice';
import type {
  AudioQualityReport,
  HealthResponse,
  ProcessPipelineResponse,
  STTMetadata,
  StructuredActionResponse,
} from '../types/api';
import { AudioQualityPanel } from '../components/AudioQualityPanel';
import { RequestResultCard } from '../components/RequestResultCard';

type PipelineStage =
  | 'idle'
  | 'recording'
  | 'processing_audio'
  | 'transcribing'
  | 'understanding'
  | 'extracting'
  | 'waiting_clarification'
  | 'awaiting_confirmation'
  | 'executing'
  | 'completed'
  | 'failed';

const STAGE_META: Record<PipelineStage, { label: string; tone: string }> = {
  idle: { label: 'Ready', tone: 'bg-slate-100 text-slate-700 border-slate-200' },
  recording: { label: 'Recording microphone audio...', tone: 'bg-rose-50 text-rose-800 border-rose-200' },
  processing_audio: { label: 'Processing audio & checking noise...', tone: 'bg-indigo-50 text-indigo-800 border-indigo-200' },
  transcribing: { label: 'Transcribing speech...', tone: 'bg-indigo-50 text-indigo-800 border-indigo-200' },
  understanding: { label: 'Understanding Telugu-English request...', tone: 'bg-indigo-50 text-indigo-800 border-indigo-200' },
  extracting: { label: 'Extracting details & checking context...', tone: 'bg-indigo-50 text-indigo-800 border-indigo-200' },
  waiting_clarification: { label: 'Waiting for clarification', tone: 'bg-amber-50 text-amber-800 border-amber-200' },
  awaiting_confirmation: { label: 'Awaiting confirmation', tone: 'bg-indigo-50 text-indigo-800 border-indigo-200' },
  executing: { label: 'Executing action...', tone: 'bg-sky-50 text-sky-800 border-sky-200' },
  completed: { label: 'Successfully completed', tone: 'bg-emerald-50 text-emerald-800 border-emerald-200' },
  failed: { label: 'Failed — see details below', tone: 'bg-rose-50 text-rose-800 border-rose-200' },
};

interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  timestamp: string;
  inputType?: 'text' | 'audio';
  audioUrl?: string | null;
  audioQuality?: AudioQualityReport | null;
  sttMetadata?: STTMetadata | null;
  contextNote?: string | null;
  multiIntentNote?: string | null;
  requests?: StructuredActionResponse[];
  handoffLinks?: { platform: string; url: string; note: string }[];
  isError?: boolean;
}

const STARTER_PROMPTS = [
  'Naaku appointment book cheyyali.',
  'Naaku tomorrow 10 AM ki appointment book cheyyali.',
  'My order ORD-1001 status enti?',
  'Complaint register cheyyandi.',
  'Appointment book cheyyali tomorrow 11 AM ki and order ORD-1002 status kuda check cheyyali.',
];

const MAX_CLIENT_UPLOAD_MB = 15;
const ALLOWED_EXTS = ['.wav', '.webm', '.ogg', '.mp3', '.m4a', '.flac'];

interface VoiceAssistantProps {
  sessionId: string;
  onSessionIdChange: (id: string) => void;
  health: HealthResponse | null;
}

function makeMsgId(): string {
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

function stageFromResponse(resp: ProcessPipelineResponse): PipelineStage {
  if (resp.conversation_action === 'executed') return 'completed';
  if (resp.conversation_action === 'cancelled') return 'idle';
  const reqs = resp.requests || [];
  if (reqs.some((r) => r.status === 'EXECUTED')) return 'completed';
  if (reqs.some((r) => r.status === 'FAILED')) return 'failed';
  if (reqs.some((r) => r.status === 'AWAITING_CONFIRMATION')) return 'awaiting_confirmation';
  if (reqs.some((r) => r.status === 'NEEDS_CLARIFICATION' || r.status === 'UNKNOWN')) {
    return 'waiting_clarification';
  }
  return 'idle';
}

export const VoiceAssistant: React.FC<VoiceAssistantProps> = ({
  sessionId,
  onSessionIdChange,
  health,
}) => {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [textInput, setTextInput] = useState('');
  const [showVoicePanel, setShowVoicePanel] = useState(false);
  const [useContext, setUseContext] = useState(true);
  const [applyDenoise, setApplyDenoise] = useState(true);
  const [languageHint, setLanguageHint] = useState<string>('en');

  const [stage, setStage] = useState<PipelineStage>('idle');
  const [apiError, setApiError] = useState<string | null>(null);
  const [editableTranscript, setEditableTranscript] = useState<string | null>(null);
  const [pendingSttMeta, setPendingSttMeta] = useState<STTMetadata | null>(null);
  const [pendingAudioQuality, setPendingAudioQuality] = useState<AudioQualityReport | null>(null);
  const [activeUniversalWorkflow, setActiveUniversalWorkflow] = useState(false);
  const [draftCart, setDraftCart] = useState<{ name: string; quantity: number }[]>([]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const recorder = useAudioRecorder();

  const isBusy =
    stage === 'processing_audio' ||
    stage === 'transcribing' ||
    stage === 'understanding' ||
    stage === 'extracting' ||
    stage === 'executing';

  const processAudioFileRef = useRef<(file: File, previewUrl: string | null, fromHandsFree?: boolean) => Promise<void>>(
    async () => undefined
  );
  const handsFree = useHandsFreeVoice({
    selectedDeviceId: recorder.selectedDeviceId,
    isBusy,
    onUtterance: (file, previewUrl) => {
      void processAudioFileRef.current(file, previewUrl, true);
    },
  });

  const activeStage: PipelineStage = recorder.isRecording ? 'recording' : stage;

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, activeStage]);

  const pushMessage = (msg: Omit<ChatMessage, 'id' | 'timestamp'>) => {
    setMessages((prev) => [
      ...prev,
      {
        ...msg,
        id: makeMsgId(),
        timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      },
    ]);
  };

  const handlePipelineSuccess = (resp: ProcessPipelineResponse) => {
    const text =
      resp.assistant_message ||
      resp.requests[0]?.assistant_message ||
      'Processed your request.';
    pushMessage({
      role: 'assistant',
      text,
      audioQuality: resp.audio_quality,
      sttMetadata: resp.stt_metadata,
      contextNote: resp.context_note,
      multiIntentNote: resp.is_multi_intent ? resp.multi_intent_note : null,
      requests: resp.requests,
    });
    setStage(stageFromResponse(resp));
  };

  const formatAutoOpenReply = (wfResp: {
    assistant_message: string;
    workflow_type?: string | null;
    auto_open?: boolean;
    handoff_links?: { platform: string; url: string; note: string }[];
  }): string => {
    const links = wfResp.handoff_links || [];
    if ((wfResp.auto_open || wfResp.workflow_type === 'OPEN_SITE') && links.length > 0) {
      const target = links[0];
      if (/^https?:\/\//i.test(target.url)) {
        try {
          const opened = window.open(target.url, '_blank', 'noopener,noreferrer');
          if (opened) {
            return `${wfResp.assistant_message} (Opened ${target.platform} in a new tab.)`;
          }
          return `${wfResp.assistant_message} Your browser blocked the automatic popup — click **Open ${target.platform}** below, or allow popups for this site so voice commands open apps directly.`;
        } catch {
          return `${wfResp.assistant_message} Click **Open ${target.platform}** below to launch it.`;
        }
      }
    }
    return wfResp.assistant_message;
  };

  const looksLikeOpenAppCommand = (text: string): boolean => {
    const lower = text.toLowerCase();
    const apps = /\b(swiggy|swigi|swigy|zomato|jomato|flipkart|flip\s*card|flip\s*cart|amazon|myntra|ajio|blinkit|bigbasket|zepto|irctc|redbus|makemytrip|bookmyshow|uber|ola|rapido|youtube|gmail|whatsapp|google\s*maps|maps)\b/;
    const verbs = /\b(open|launch|go\s+to|start|teeyu|teeyi|teeyandi)\b/;
    const payment = /\b(make\s+payment|payment\s+scanner|open\s+(?:the\s+)?scanner|upi\s+scanner|scan\s+(?:and|&)\s+pay|pay\s+(?:in|on|via)\s+(?:swiggy|zomato|flipkart|amazon)|pay\s+now|checkout|payment\s+chey|payment\s+cheyyi)\b/;
    const addFood = /\b(add|put|include|vesey|veyyi|pettu|pettandi)\b.*\b(biryani|biriyani|veb\s+bir|dosa|idli|pizza|burger|pulao|meals|noodles|fried\s+rice)\b/;
    return (apps.test(lower) && verbs.test(lower)) || payment.test(lower) || addFood.test(lower);
  };

  const applyWorkflowResponse = (
    wfResp: Awaited<ReturnType<typeof api.workflowTurn>>,
    extra?: { audioQuality?: AudioQualityReport | null; sttMetadata?: STTMetadata | null }
  ) => {
    const finished = ['ORDER_PLACED', 'OFFICIAL_HANDOFF', 'EXECUTED', 'CANCELLED', 'NOT_CONNECTED'].includes(wfResp.stage);
    setActiveUniversalWorkflow(!finished);
    if (Array.isArray(wfResp.cart_items)) {
      setDraftCart(wfResp.cart_items.map((it) => ({ name: it.name, quantity: it.quantity || 1 })));
    } else if (wfResp.stage === 'CANCELLED' || wfResp.stage === 'ORDER_PLACED') {
      setDraftCart([]);
    }
    pushMessage({
      role: 'assistant',
      text: formatAutoOpenReply(wfResp),
      audioQuality: extra?.audioQuality,
      sttMetadata: extra?.sttMetadata,
      handoffLinks: wfResp.handoff_links || [],
    });
    setStage(
      wfResp.stage === 'ORDER_PLACED' || wfResp.stage === 'EXECUTED' || wfResp.stage === 'OFFICIAL_HANDOFF'
        ? 'completed'
        : wfResp.stage === 'AWAITING_CONFIRMATION'
          ? 'awaiting_confirmation'
          : wfResp.stage === 'CANCELLED'
            ? 'idle'
            : 'waiting_clarification'
    );
  };

  const sendTextTurn = async (rawText: string, sttMeta?: STTMetadata | null) => {
    const cleaned = rawText.trim();
    if (!cleaned) {
      setApiError('Please enter a Telugu-English message or reply.');
      return;
    }
    setApiError(null);
    pushMessage({ role: 'user', text: cleaned, inputType: sttMeta ? 'audio' : 'text' });
    setTextInput('');
    setStage('understanding');

    try {
      // If a Universal Action workflow (food, train, grocery, dress, ride, reminder, etc.) is active,
      // OR user explicitly asked to open a supported app (e.g. "open swiggy app"),
      // handle it seamlessly right here in the main Voice Assistant chat!
      if (activeUniversalWorkflow || looksLikeOpenAppCommand(cleaned)) {
        const wfResp = await api.workflowTurn({ text: cleaned, sessionId });
        if (wfResp.workflow_type) {
          applyWorkflowResponse(wfResp);
          return;
        }
      }

      const resp = await api.processText({
        text: cleaned,
        sessionId,
        useContext,
        sttMetadata: sttMeta,
      });

      // Automatically hand off food, ticket, dress, grocery, ride, call, and utility requests
      // to the unified Universal Actions engine so the user NEVER hits a dead end in Voice Assistant!
      const firstReq = resp.requests[0];
      if (
        resp.requests.length === 1 &&
        firstReq.intent === 'UNKNOWN' &&
        !firstReq.context_applied
      ) {
        const wfResp = await api.workflowTurn({ text: cleaned, sessionId });
        if (wfResp.workflow_type) {
          applyWorkflowResponse(wfResp);
          return;
        }
      }

      setStage('extracting');
      handlePipelineSuccess(resp);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Failed to process request.';
      setApiError(msg);
      setStage('failed');
      pushMessage({ role: 'assistant', text: msg, isError: true });
    }
  };

  const handleTextSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    await sendTextTurn(textInput);
  };

  const validateSelectedFile = (file: File): string | null => {
    const ext = file.name.includes('.') ? file.name.slice(file.name.lastIndexOf('.')).toLowerCase() : '';
    if (!ALLOWED_EXTS.includes(ext) && !file.type.startsWith('audio/')) {
      return `Unsupported audio format (${file.name}). Allowed: ${ALLOWED_EXTS.join(', ')}.`;
    }
    if (file.size === 0) {
      return 'The selected audio file is empty (0 bytes).';
    }
    if (file.size > MAX_CLIENT_UPLOAD_MB * 1024 * 1024) {
      return `Audio file exceeds the ${MAX_CLIENT_UPLOAD_MB} MB upload limit.`;
    }
    return null;
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0] || null;
    e.target.value = '';
    if (!file) return;
    const validationErr = validateSelectedFile(file);
    if (validationErr) {
      setApiError(validationErr);
      return;
    }
    setApiError(null);
    setPendingAudioQuality(null);
    setPendingSttMeta(null);
    setEditableTranscript(null);
    recorder.setUploadedFile(file);
  };

  const handleTranscribeOnly = async () => {
    if (!recorder.audioFile) {
      setApiError('Record audio or choose an audio file first.');
      return;
    }
    setApiError(null);
    setStage('processing_audio');
    try {
      setStage('transcribing');
      const resp = await api.transcribeAudio({
        file: recorder.audioFile,
        applyDenoise,
        languageHint,
      });
      setPendingAudioQuality(resp.audio_quality);
      setPendingSttMeta(resp.stt_metadata);
      setEditableTranscript(resp.transcription);
      setStage('idle');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Speech transcription failed.';
      setApiError(msg);
      setStage('failed');
    }
  };

  const processAudioFile = async (file: File, previewUrl: string | null, fromHandsFree = false) => {
    setApiError(null);
    setStage('processing_audio');
    const fileLabel = file.name;

    try {
      setStage('transcribing');
      const resp = await api.processAudio({
        file,
        sessionId,
        useContext,
        applyDenoise,
        languageHint,
      });

      const userShown =
        resp.recognized_transcription && resp.recognized_transcription.trim()
          ? resp.recognized_transcription
          : `[Voice clip: ${fileLabel}]`;
      pushMessage({
        role: 'user',
        text: userShown,
        inputType: 'audio',
        audioUrl: previewUrl,
        audioQuality: resp.audio_quality,
        sttMetadata: resp.stt_metadata,
      });

      const transcriptText = (resp.recognized_transcription || '').trim();
      if (resp.recognized_transcription !== null) {
        setEditableTranscript(resp.recognized_transcription);
        setPendingSttMeta(resp.stt_metadata);
        setPendingAudioQuality(resp.audio_quality);
      }

      // CRITICAL FIX: Route VOICE transcriptions through the EXACT same Universal Actions
      // workflow engine that text uses, so spoken food/ticket/dress/grocery/ride/call/utility
      // commands work identically to typed commands!
      const firstReq = resp.requests[0];
      const shouldUseUniversal =
        transcriptText.length > 0 &&
        (activeUniversalWorkflow ||
          looksLikeOpenAppCommand(transcriptText) ||
          (resp.requests.length === 1 && firstReq?.intent === 'UNKNOWN' && !firstReq?.context_applied));

      if (shouldUseUniversal) {
        const wfResp = await api.workflowTurn({ text: transcriptText, sessionId });
        if (wfResp.workflow_type) {
          applyWorkflowResponse(wfResp, { audioQuality: resp.audio_quality, sttMetadata: resp.stt_metadata });
          // Only keep panel open on manual recording when confidence is very low
          const lowLp = resp.stt_metadata?.avg_logprob != null && resp.stt_metadata.avg_logprob < -1.1;
          if (!fromHandsFree) setShowVoicePanel(lowLp);
          return;
        }
      }

      handlePipelineSuccess(resp);
      const lowLp = resp.stt_metadata?.avg_logprob != null && resp.stt_metadata.avg_logprob < -1.1;
      if (!fromHandsFree) setShowVoicePanel(lowLp);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : 'Audio processing failed.';
      setApiError(msg);
      setStage('failed');
      pushMessage({ role: 'assistant', text: msg, isError: true });
    }
  };

  processAudioFileRef.current = processAudioFile;

  const handleProcessAudio = async () => {
    if (!recorder.audioFile) {
      setApiError('Record audio or choose an audio file first.');
      return;
    }
    await processAudioFile(recorder.audioFile, recorder.audioUrl, false);
  };

  const handleSubmitCorrectedTranscript = async () => {
    const cleaned = (editableTranscript || '').trim();
    if (!cleaned) {
      setApiError('Transcription is empty. Please edit it or record again.');
      return;
    }
    await sendTextTurn(cleaned, pendingSttMeta);
    setEditableTranscript(null);
    setShowVoicePanel(false);
  };

  const handleCardUpdated = (updated: StructuredActionResponse) => {
    setMessages((prev) =>
      prev.map((m) => {
        if (!m.requests) return m;
        const found = m.requests.some((r) => r.request_id === updated.request_id);
        if (!found) return m;
        return {
          ...m,
          requests: m.requests.map((r) => (r.request_id === updated.request_id ? updated : r)),
        };
      })
    );

    if (updated.status === 'EXECUTED') {
      setStage('completed');
      pushMessage({
        role: 'assistant',
        text: updated.assistant_message || 'Action completed and saved in the local database.',
      });
    } else if (updated.status === 'CANCELLED') {
      setStage('idle');
      pushMessage({
        role: 'assistant',
        text: updated.assistant_message || "Okay, I've cancelled that request.",
      });
    } else if (updated.status === 'AWAITING_CONFIRMATION') {
      setStage('awaiting_confirmation');
      if (updated.confirmation_prompt) {
        pushMessage({ role: 'assistant', text: updated.confirmation_prompt });
      }
    } else if (updated.status === 'NEEDS_CLARIFICATION') {
      setStage('waiting_clarification');
      if (updated.clarification_prompt) {
        pushMessage({ role: 'assistant', text: updated.clarification_prompt });
      }
    } else if (updated.status === 'FAILED') {
      setStage('failed');
      pushMessage({
        role: 'assistant',
        text: updated.error_message || 'Action execution failed.',
        isError: true,
      });
    }
  };

  const handleNewConversation = async () => {
    setApiError(null);
    setMessages([]);
    setActiveUniversalWorkflow(false);
    setDraftCart([]);
    setEditableTranscript(null);
    setPendingSttMeta(null);
    setPendingAudioQuality(null);
    recorder.resetRecording();
    setStage('idle');
    try {
      await api.clearContext(sessionId);
    } catch {
      // ignore clear error
    }
    const fresh = `sess-${Math.random().toString(36).slice(2, 10)}`;
    onSessionIdChange(fresh);
  };

  const formatTimer = (sec: number) => {
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  };

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Conversational Voice Assistant</h2>
          <p className="text-sm text-slate-600 mt-0.5">
            Speak or type in Telugu-English (Tenglish). Reply naturally to answer clarifications or say &ldquo;Yes&rdquo; / &ldquo;No&rdquo; to confirm.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border font-medium ${STAGE_META[activeStage].tone}`}>
            {(isBusy || recorder.isRecording) && (
              <span className={`w-2 h-2 rounded-full ${recorder.isRecording ? 'bg-rose-600 animate-pulse' : 'bg-indigo-600 animate-pulse'}`} />
            )}
            {STAGE_META[activeStage].label}
          </span>
          <div className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md bg-white border border-slate-200">
            <span className="text-slate-500">Session:</span>
            <input
              type="text"
              value={sessionId}
              onChange={(e) => onSessionIdChange(e.target.value)}
              aria-label="Session ID"
              className="w-24 font-mono text-slate-900 bg-transparent border-none p-0 focus:outline-none focus:ring-0"
            />
          </div>
          <button
            type="button"
            onClick={() => void handleNewConversation()}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50 font-medium"
          >
            <Plus className="w-3.5 h-3.5" />
            New Chat
          </button>
        </div>
      </div>

      {/* Main Conversation Stream — ALWAYS keeps a comfortable visible height */}
      <div className="card flex flex-col">
        <div className="overflow-y-auto p-4 sm:p-5 space-y-4 h-[52vh] min-h-[300px] max-h-[560px]">
          {messages.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center py-8 space-y-4">
              <div className="w-10 h-10 rounded-full bg-indigo-50 border border-indigo-200 flex items-center justify-center text-indigo-700">
                <Bot className="w-5 h-5" />
              </div>
              <div className="max-w-md">
                <h3 className="text-sm font-semibold text-slate-900">Start a Telugu-English conversation</h3>
                <p className="text-xs text-slate-600 mt-1">
                  Supported actions: <strong>Book an appointment</strong>, <strong>Check order status</strong> (demo IDs <code className="font-mono">ORD-1001</code>–<code className="font-mono">ORD-1005</code>), and <strong>Register a complaint</strong>.
                </p>
              </div>
              <div className="flex flex-wrap justify-center gap-2 max-w-2xl">
                {STARTER_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    onClick={() => void sendTextTurn(prompt)}
                    disabled={isBusy}
                    className="px-3 py-1.5 text-xs rounded-md border border-slate-200 bg-slate-50 text-slate-700 hover:bg-indigo-50 hover:border-indigo-200 hover:text-indigo-800 transition-colors"
                  >
                    &ldquo;{prompt}&rdquo;
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex gap-2.5 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {msg.role === 'assistant' && (
                  <div className="w-7 h-7 rounded-full bg-indigo-50 border border-indigo-200 flex items-center justify-center text-indigo-700 shrink-0 mt-0.5">
                    <Bot className="w-4 h-4" />
                  </div>
                )}

                <div className={`space-y-2 ${msg.role === 'user' ? 'max-w-[82%] items-end flex flex-col' : 'max-w-[92%] w-full'}`}>
                  <div
                    className={`rounded-lg px-3.5 py-2.5 text-sm whitespace-pre-line ${
                      msg.role === 'user'
                        ? 'bg-indigo-700 text-white'
                        : msg.isError
                          ? 'bg-rose-50 border border-rose-200 text-rose-900'
                          : 'bg-slate-100 border border-slate-200 text-slate-900'
                    }`}
                  >
                    {msg.text}
                    <div
                      className={`text-[10px] mt-1 font-mono ${
                        msg.role === 'user' ? 'text-indigo-200' : 'text-slate-500'
                      }`}
                    >
                      {msg.timestamp}
                      {msg.inputType === 'audio' ? ' · voice' : ''}
                    </div>
                  </div>

                  {msg.audioUrl && (
                    <audio controls src={msg.audioUrl} className="w-72 max-w-full h-8" />
                  )}

                  {msg.audioQuality && <AudioQualityPanel quality={msg.audioQuality} />}

                  {msg.multiIntentNote && (
                    <div className="p-2.5 rounded-md bg-sky-50 border border-sky-200 text-xs text-sky-900">
                      <strong>Multi-Intent:</strong> {msg.multiIntentNote}
                    </div>
                  )}

                  {msg.handoffLinks && msg.handoffLinks.length > 0 && (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {msg.handoffLinks.map((lnk, idx) => (
                        <a
                          key={idx}
                          href={lnk.url.startsWith('/api/') ? `${getApiBaseUrl()}${lnk.url}` : lnk.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="block p-2.5 rounded-md bg-white border border-indigo-200 hover:bg-indigo-50 text-xs"
                        >
                          <div className="font-semibold text-indigo-800 inline-flex items-center gap-1">
                            {lnk.platform} <ExternalLink className="w-3 h-3" />
                          </div>
                          <div className="text-[11px] text-slate-600 mt-0.5">{lnk.note}</div>
                        </a>
                      ))}
                    </div>
                  )}

                  {msg.requests &&
                    msg.requests.map((req, idx) => (
                      <RequestResultCard
                        key={req.request_id}
                        request={req}
                        titlePrefix={msg.requests && msg.requests.length > 1 ? `Request ${idx + 1}` : undefined}
                        onUpdated={handleCardUpdated}
                      />
                    ))}
                </div>

                {msg.role === 'user' && (
                  <div className="w-7 h-7 rounded-full bg-slate-200 flex items-center justify-center text-slate-700 shrink-0 mt-0.5">
                    <User className="w-4 h-4" />
                  </div>
                )}
              </div>
            ))
          )}
          <div ref={chatEndRef} />
        </div>

        {/* Composer */}
        <form onSubmit={handleTextSubmit} className="border-t border-slate-200 bg-white p-3 space-y-2 rounded-b-lg">
          {draftCart.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-2 rounded-md bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
              <div className="inline-flex items-center gap-1.5 flex-wrap">
                <ShoppingBag className="w-3.5 h-3.5 text-emerald-700 shrink-0" />
                <span className="font-semibold">Local draft cart:</span>
                <span>{draftCart.map((it) => `${it.name} × ${it.quantity}`).join(', ')}</span>
                <span className="text-[10px] text-emerald-700">(not synced to Swiggy)</span>
              </div>
              <button
                type="button"
                onClick={async () => {
                  try {
                    await api.workflowCart({ sessionId, action: 'clear' });
                    setDraftCart([]);
                  } catch {
                    setDraftCart([]);
                  }
                }}
                className="text-[11px] font-medium text-emerald-800 hover:text-emerald-950 underline"
              >
                Clear cart
              </button>
            </div>
          )}

          {handsFree.error && (
            <div className="flex items-start gap-2 p-2 rounded bg-amber-50 border border-amber-200 text-xs text-amber-900">
              <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-600" />
              <span>{handsFree.error}</span>
            </div>
          )}

          {handsFree.isEnabled && (
            <div className="flex items-center justify-between gap-3 px-2.5 py-1.5 rounded-md bg-indigo-50 border border-indigo-200 text-[11px] text-indigo-900">
              <div className="inline-flex items-center gap-2">
                <span
                  className={`w-2 h-2 rounded-full ${
                    isBusy
                      ? 'bg-amber-500 animate-pulse'
                      : handsFree.isSpeaking
                        ? 'bg-rose-600 animate-ping'
                        : 'bg-emerald-600 animate-pulse'
                  }`}
                />
                <span className="font-semibold">
                  {isBusy
                    ? 'Processing command...'
                    : handsFree.isSpeaking
                      ? 'Hearing your voice...'
                      : 'Always-On Mic listening (this tab only)'}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <div className="w-20 h-1.5 rounded-full bg-indigo-100 overflow-hidden">
                  <div
                    className={`h-full transition-all duration-75 ${handsFree.isSpeaking ? 'bg-rose-600' : 'bg-emerald-600'}`}
                    style={{ width: `${Math.round(handsFree.audioLevel * 100)}%` }}
                  />
                </div>
                <button
                  type="button"
                  onClick={() => handsFree.disable()}
                  className="text-[11px] font-semibold text-indigo-800 hover:text-indigo-950"
                >
                  Turn Off
                </button>
              </div>
            </div>
          )}

          {apiError && (
            <div className="flex items-start gap-2 p-2 rounded bg-rose-50 border border-rose-200 text-xs text-rose-800">
              <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-rose-600" />
              <span>{apiError}</span>
            </div>
          )}

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                if (handsFree.isEnabled) handsFree.disable();
                setShowVoicePanel((v) => !v);
              }}
              aria-label="Toggle voice recorder panel"
              className={`p-2.5 rounded-md border transition-colors ${
                showVoicePanel || recorder.isRecording
                  ? 'bg-rose-50 border-rose-300 text-rose-700'
                  : 'bg-slate-50 border-slate-300 text-slate-700 hover:bg-slate-100'
              }`}
              title={showVoicePanel ? 'Hide voice recorder' : 'Open voice recorder & audio upload'}
            >
              <Mic className="w-4 h-4" />
            </button>

            <button
              type="button"
              onClick={() => {
                if (!handsFree.isEnabled && recorder.isRecording) {
                  recorder.stopRecording();
                }
                void handsFree.toggle();
              }}
              aria-label="Toggle optional hands-free mic"
              className={`inline-flex items-center gap-1.5 px-2.5 py-2.5 rounded-md border text-[11px] font-semibold transition-colors whitespace-nowrap ${
                handsFree.isEnabled
                  ? 'bg-emerald-600 border-emerald-700 text-white hover:bg-emerald-700'
                  : 'bg-slate-50 border-slate-300 text-slate-700 hover:bg-slate-100'
              }`}
              title="Optional hands-free mode (off by default)"
            >
              <Radio className="w-3.5 h-3.5" />
              {handsFree.isEnabled ? 'Auto-Mic ON' : 'Auto-Mic'}
            </button>

            <input
              type="text"
              value={textInput}
              onChange={(e) => setTextInput(e.target.value)}
              placeholder='Type in Telugu-English (e.g., "Naaku appointment book cheyyali", "Friday", "10 AM", or "Yes")...'
              className="flex-1 px-3 py-2 text-sm rounded-md border border-slate-300 bg-white text-slate-900 placeholder:text-slate-400"
            />

            <button
              type="submit"
              disabled={isBusy || !textInput.trim()}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800 disabled:opacity-50"
            >
              {isBusy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
              Send
            </button>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 px-1">
            <label className="inline-flex items-center gap-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={useContext}
                onChange={(e) => setUseContext(e.target.checked)}
                className="rounded border-slate-300 text-indigo-700"
              />
              Keep conversation context (follow-ups, corrections &amp; Yes/No confirmation)
            </label>
            <button
              type="button"
              onClick={() => setShowVoicePanel((v) => !v)}
              className="text-indigo-700 hover:text-indigo-900 font-medium"
            >
              {showVoicePanel ? 'Hide Mic Recorder' : 'Open Mic Recorder'}
            </button>
          </div>
        </form>
      </div>

      {/* Separate Collapsible Voice / Upload Card BELOW the chat — NEVER squishes the chat! */}
      {showVoicePanel && (
        <div className="card bg-slate-50 p-4 space-y-3">
          <div className="flex items-center justify-between border-b border-slate-200 pb-2">
            <span className="text-xs font-semibold text-slate-900 inline-flex items-center gap-1.5">
              <Mic className="w-3.5 h-3.5 text-rose-600" />
              Voice Recorder &amp; Audio Upload
            </span>
            <button
              type="button"
              onClick={() => setShowVoicePanel(false)}
              aria-label="Close voice recorder"
              className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded border border-slate-300 bg-white text-slate-700 hover:bg-slate-100"
            >
              <X className="w-3 h-3" />
              Hide
            </button>
          </div>

          {health && !health.stt_available && (
            <div className="flex items-start gap-2 p-2.5 rounded-md bg-amber-50 border border-amber-200 text-xs text-amber-900">
              <AlertCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              <div>
                <span className="font-semibold">Speech model ({health.stt_provider}): </span>
                {health.stt_status_detail}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {/* Recorder */}
            <div className="p-3 rounded-md bg-white border border-slate-200 space-y-2.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-900 inline-flex items-center gap-1.5">
                  <Volume2 className="w-3.5 h-3.5 text-slate-500" />
                  Direct PCM Mic Recorder (16 kHz WAV)
                </span>
                <span className="font-mono text-slate-600">
                  {recorder.isRecording ? `REC ${formatTimer(recorder.durationSec)}` : formatTimer(recorder.durationSec)}
                </span>
              </div>

              <div className="flex items-center gap-1.5">
                <select
                  value={recorder.selectedDeviceId}
                  onChange={(e) => recorder.setSelectedDeviceId(e.target.value)}
                  disabled={recorder.isRecording}
                  aria-label="Select microphone"
                  className="flex-1 min-w-0 px-2 py-1 text-xs rounded border border-slate-300 bg-white text-slate-800"
                >
                  {recorder.devices.length === 0 ? (
                    <option value="">Default microphone</option>
                  ) : (
                    recorder.devices.map((d) => (
                      <option key={d.deviceId} value={d.deviceId}>
                        {d.label}
                      </option>
                    ))
                  )}
                </select>
                <button
                  type="button"
                  onClick={() => void recorder.refreshDevices()}
                  title="Refresh microphone list"
                  className="p-1.5 rounded border border-slate-300 bg-white hover:bg-slate-50 text-slate-600"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                </button>
              </div>

              <div className="space-y-1">
                <div className="h-2.5 w-full bg-slate-200 rounded-full overflow-hidden">
                  <div
                    className={`h-full transition-all duration-75 ${
                      recorder.audioLevel > 0.08
                        ? 'bg-emerald-600'
                        : recorder.isRecording
                          ? 'bg-amber-500'
                          : 'bg-slate-400'
                    }`}
                    style={{ width: `${Math.round(recorder.audioLevel * 100)}%` }}
                  />
                </div>
                <div className="flex justify-between text-[10px] font-mono text-slate-500">
                  <span>{recorder.isRecording ? `Live level: ${(recorder.audioLevel * 100).toFixed(0)}%` : 'Mic idle'}</span>
                  <span>{recorder.diagnostics.rms !== null ? `Last RMS=${recorder.diagnostics.rms} Peak=${recorder.diagnostics.peak}` : ''}</span>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {!recorder.isRecording ? (
                  <button
                    type="button"
                    onClick={() => void recorder.startRecording()}
                    disabled={isBusy || recorder.isConverting}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50"
                  >
                    <Mic className="w-3.5 h-3.5" />
                    {recorder.audioFile ? 'Re-record' : 'Start Recording'}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={recorder.stopRecording}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md bg-slate-900 text-white hover:bg-slate-800"
                  >
                    <Square className="w-3.5 h-3.5" />
                    Stop Recording
                  </button>
                )}

                {recorder.audioFile && !recorder.isRecording && (
                  <button
                    type="button"
                    onClick={() => {
                      recorder.resetRecording();
                      setPendingAudioQuality(null);
                      setPendingSttMeta(null);
                      setEditableTranscript(null);
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs rounded-md border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Clear
                  </button>
                )}
              </div>
            </div>

            {/* Upload + Options */}
            <div className="p-3 rounded-md bg-white border border-slate-200 flex flex-col justify-between gap-2.5 text-xs">
              <div>
                <div className="font-semibold text-slate-900 mb-1">Upload Audio / Processing Options</div>
                <p className="text-[11px] text-slate-500">
                  WAV works out-of-the-box. MP3/OGG/WebM/M4A/FLAC require <code className="font-mono">ffmpeg</code>. For Tenglish speech, prefer <strong>English (en)</strong> or <strong>Telugu (te)</strong>.
                </p>
              </div>

              <input
                ref={fileInputRef}
                type="file"
                accept="audio/*,.wav,.webm,.ogg,.mp3,.m4a,.flac"
                onChange={handleFileChange}
                className="hidden"
              />
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isBusy || recorder.isRecording}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
                >
                  <Upload className="w-3.5 h-3.5" />
                  Choose Audio File
                </button>
                <label className="inline-flex items-center gap-1.5 text-slate-700">
                  <input
                    type="checkbox"
                    checked={applyDenoise}
                    onChange={(e) => setApplyDenoise(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Noise reduction
                </label>
                <select
                  value={languageHint}
                  onChange={(e) => setLanguageHint(e.target.value)}
                  aria-label="Language hint"
                  className="px-2 py-1 text-xs rounded border border-slate-300 bg-white"
                >
                  <option value="en">English / Tenglish (en)</option>
                  <option value="te">Telugu (te)</option>
                  <option value="auto">Auto</option>
                </select>
              </div>
            </div>
          </div>

          {recorder.error && (
            <div className="p-2.5 rounded-md bg-rose-50 border border-rose-200 text-xs text-rose-800">
              {recorder.error}
            </div>
          )}

          {recorder.audioUrl && recorder.audioFile && (
            <div className="p-3 rounded-md bg-white border border-slate-200 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <span className="font-semibold text-slate-900">
                  Preview: <span className="font-mono font-normal">{recorder.audioFile.name}</span>
                </span>
                <span className="font-mono text-slate-500">
                  {(recorder.audioFile.size / 1024).toFixed(1)} KB
                  {recorder.diagnostics.captureMethod ? ` · ${recorder.diagnostics.captureMethod}` : ''}
                  {recorder.diagnostics.isSilentWarning ? ' · SILENT!' : ''}
                </span>
              </div>
              <audio controls src={recorder.audioUrl} className="w-full h-8" />
              <div className="flex flex-wrap items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={() => void handleTranscribeOnly()}
                  disabled={isBusy}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md border border-slate-300 bg-white text-slate-800 hover:bg-slate-50 disabled:opacity-50"
                >
                  <Wand2 className="w-3.5 h-3.5" />
                  Transcribe Only (Edit First)
                </button>
                <button
                  type="button"
                  onClick={() => void handleProcessAudio()}
                  disabled={isBusy}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800 disabled:opacity-50"
                >
                  {isBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                  Transcribe &amp; Send
                </button>
              </div>
            </div>
          )}

          {pendingAudioQuality && <AudioQualityPanel quality={pendingAudioQuality} />}

          {editableTranscript !== null && (
            <div className="p-3 rounded-md border border-indigo-200 bg-indigo-50/60 space-y-2">
              <label htmlFor="edit-stt-text" className="block text-xs font-semibold text-indigo-950">
                Review / Correct Transcription Before Sending
              </label>
              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  id="edit-stt-text"
                  type="text"
                  value={editableTranscript}
                  onChange={(e) => setEditableTranscript(e.target.value)}
                  className="flex-1 px-3 py-1.5 text-sm rounded border border-indigo-200 bg-white text-slate-900"
                />
                <button
                  type="button"
                  onClick={() => void handleSubmitCorrectedTranscript()}
                  disabled={isBusy}
                  className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-md bg-indigo-700 text-white hover:bg-indigo-800 disabled:opacity-50"
                >
                  <Send className="w-3.5 h-3.5" />
                  Send Corrected Text
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
