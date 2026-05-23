"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import {
  Mic, MicOff, Volume2, VolumeX, Send, Brain,
  Lightbulb, Search, StopCircle, Sparkles, BookOpen, Trash2, GraduationCap
} from "lucide-react";
import { apiClient, API_BASE_URL } from "@/lib/api";

type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: { notebook_name?: string; document_name?: string; document_title?: string; text?: string; document_id?: string; chunk_preview?: string }[];
  mode?: string;
  timestamp?: Date;
};

type Mode = "research" | "brainstorm" | "study" | "chat";

const modeConfig: Record<Mode, {
  icon: React.ReactNode;
  label: string;
  color: string;
  activeBg: string;
  activeBorder: string;
  desc: string;
  gradient: string;
}> = {
  research: {
    icon: <Search size={14} />,
    label: "Research",
    color: "text-blue-400",
    activeBg: "bg-blue-500/15",
    activeBorder: "border-blue-500/40",
    desc: "Search across all your notebooks",
    gradient: "from-blue-500/20 to-blue-600/5",
  },
  brainstorm: {
    icon: <Lightbulb size={14} />,
    label: "Brainstorm",
    color: "text-amber-400",
    activeBg: "bg-amber-500/15",
    activeBorder: "border-amber-500/40",
    desc: "Generate ideas and creative insights from your documents",
    gradient: "from-amber-500/20 to-amber-600/5",
  },
  study: {
    icon: <GraduationCap size={14} />,
    label: "Study",
    color: "text-emerald-400",
    activeBg: "bg-emerald-500/15",
    activeBorder: "border-emerald-500/40",
    desc: "Review concepts, generate flashcards, and test knowledge",
    gradient: "from-emerald-500/20 to-emerald-600/5",
  },
  chat: {
    icon: <Brain size={14} />,
    label: "Chat",
    color: "text-purple-400",
    activeBg: "bg-purple-500/15",
    activeBorder: "border-purple-500/40",
    desc: "Open-ended conversation with AI knowledge",
    gradient: "from-purple-500/20 to-purple-600/5",
  },
};

const SUGGESTIONS: Record<Mode, string[]> = {
  research: [
    "Summarize all my uploaded documents",
    "What are the main topics in my notebooks?",
    "Find information about [topic] across all sources",
  ],
  brainstorm: [
    "Generate 10 research questions from my documents",
    "What gaps exist in my current research?",
    "Suggest related topics I should explore",
  ],
  study: [
    "Create a study guide from my notes",
    "Generate a practice quiz with answers",
    "Summarize key terms and their definitions",
  ],
  chat: [
    "Explain the main concepts in my notes",
    "How can I structure my research better?",
    "What questions should I be asking?",
  ],
};

const emptyStateConfig = {
  research: {
    title: "Research Assistant",
    subtitle: "Ask anything across all your notebooks",
  },
  brainstorm: {
    title: "Brainstorming Partner",
    subtitle: "Get creative insights and ideas from your files",
  },
  study: {
    title: "Study Guide Helper",
    subtitle: "Review concepts, generate quizzes, and learn fast",
  },
  chat: {
    title: "Chat Assistant",
    subtitle: "Chat with AI knowledge on any topic",
  },
};

export default function AIChatPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isListening, setIsListening] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [mode, setMode] = useState<Mode>("research");
  const [autoSpeak, setAutoSpeak] = useState(false);
  const [voicesReady, setVoicesReady] = useState(false);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const recognitionRef = useRef<any>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // ── scroll ────────────────────────────────────────────────
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isLoading]);

  // ── load TTS voices ───────────────────────────────────────
  useEffect(() => {
    const load = () => setVoicesReady(true);
    if (typeof window !== "undefined") {
      if (window.speechSynthesis.getVoices().length) {
        setVoicesReady(true);
      } else {
        window.speechSynthesis.addEventListener("voiceschanged", load);
        return () => window.speechSynthesis.removeEventListener("voiceschanged", load);
      }
    }
  }, []);

  // ── speech recognition setup ──────────────────────────────
  useEffect(() => {
    if (typeof window === "undefined") return;
    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognition) return;

    const recognition = new SpeechRecognition();
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.lang = "en-US";

    recognition.onresult = (event: any) => {
      const transcript = event.results[0][0].transcript;
      setInput(transcript);
      setIsListening(false);
    };
    recognition.onerror = () => setIsListening(false);
    recognition.onend = () => setIsListening(false);
    recognitionRef.current = recognition;
  }, []);

  // ── auto-resize textarea ──────────────────────────────────
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 120) + "px";
  }, [input]);

  // ── voice ─────────────────────────────────────────────────
  const startListening = () => {
    if (recognitionRef.current && !isListening) {
      setIsListening(true);
      recognitionRef.current.start();
    }
  };

  const stopListening = () => {
    if (recognitionRef.current && isListening) {
      recognitionRef.current.stop();
      setIsListening(false);
    }
  };

  const speakText = useCallback((text: string) => {
    if (!autoSpeak) return;
    window.speechSynthesis.cancel();
    // Strip markdown/formatting chars for cleaner speech
    const clean = text
      .replace(/#{1,6}\s/g, "")
      .replace(/\*+/g, "")
      .replace(/_{1,2}/g, "")
      .replace(/`/g, "")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");

    const utterance = new SpeechSynthesisUtterance(clean);
    utterance.rate = 1.05;
    utterance.pitch = 1.0;
    utterance.volume = 1.0;

    if (voicesReady) {
      const voices = window.speechSynthesis.getVoices();
      const preferred = voices.find(
        (v) =>
          v.name.includes("Google") ||
          v.name.includes("Natural") ||
          v.name.includes("Premium") ||
          v.lang.startsWith("en")
      );
      if (preferred) utterance.voice = preferred;
    }

    utterance.onstart = () => setIsSpeaking(true);
    utterance.onend = () => setIsSpeaking(false);
    utterance.onerror = () => setIsSpeaking(false);
    window.speechSynthesis.speak(utterance);
  }, [autoSpeak, voicesReady]);

  const stopSpeaking = () => {
    window.speechSynthesis.cancel();
    setIsSpeaking(false);
  };

  // ── mode prompt wrapper ───────────────────────────────────
  const getModePrompt = (text: string, m: Mode) => {
    if (m === "brainstorm") {
      return `Brainstorm Mode — Using the document context as foundation, help brainstorm ideas, solutions, and creative approaches for: ${text}`;
    }
    if (m === "study") {
      return `Study Mode — Help the user study concepts, review details, or test knowledge based on document context: ${text}`;
    }
    return text;
  };

  // ── send ──────────────────────────────────────────────────
  const sendMessage = useCallback(async (text?: string) => {
    const messageText = (text ?? input).trim();
    if (!messageText || isLoading) return;

    const userMsg: Message = {
      id: `u-${Date.now()}`,
      role: "user",
      content: messageText,
      mode,
      timestamp: new Date(),
    };

    const assistantMsgId = `a-${Date.now()}`;
    const initialAssistantMsg: Message = {
      id: assistantMsgId,
      role: "assistant",
      content: "",
      sources: [],
      mode,
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMsg, initialAssistantMsg]);
    setInput("");
    setIsLoading(true);

    const history = messages.slice(-6).map((m) => {
      const content = m.content && m.content.length > 1000
        ? m.content.slice(0, 1000) + "... [Truncated for context length]"
        : m.content;
      return {
        role: m.role,
        content,
      };
    });

    const activeNotebookId =
      typeof window !== "undefined"
        ? localStorage.getItem("activeNotebookId") ?? "c0000000-0000-0000-0000-000000000000"
        : "c0000000-0000-0000-0000-000000000000";

    let finalAnswer = "";

    // ── Research Mode (Global Chat Endpoint) ────────────────
    if (mode === "research") {
      try {
        const response = await apiClient.post("/chat/global", {
          message: messageText,
          history: history,
        });

        const answer = response.data?.answer ?? "";
        const sources = response.data?.sources ?? [];
        finalAnswer = answer;

        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMsgId
              ? { ...msg, content: answer, sources }
              : msg
          )
        );
      } catch (err: any) {
        console.error("[AI Chat] Global query failed:", err);
        const errText = "I encountered an error reaching the global search endpoint. Please try again.";
        finalAnswer = errText;
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMsgId
              ? { ...msg, content: errText }
              : msg
          )
        );
      } finally {
        setIsLoading(false);
        if (autoSpeak && finalAnswer) speakText(finalAnswer);
      }
      return;
    }

    // ── Streaming (Other Modes) ─────────────────────────────
    try {
      const response = await fetch(`${API_BASE_URL}/chat/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          message: getModePrompt(messageText, mode),
          notebook_id: activeNotebookId,
          history,
        }),
      });

      if (!response.ok) {
        throw new Error(`Streaming request failed: ${response.status}`);
      }

      const reader = response.body?.getReader();
      const decoder = new TextDecoder("utf-8");
      if (!reader) {
        throw new Error("No response body reader available.");
      }

      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        // Keep the last partial line in the buffer
        buffer = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed) continue;
          if (trimmed.startsWith("data: ")) {
            const data = trimmed.slice(6);
            if (data.startsWith("[SOURCES]")) {
              try {
                const sourcesJson = JSON.parse(data.slice(9).trim());
                setMessages((prev) =>
                  prev.map((msg) =>
                    msg.id === assistantMsgId
                      ? { ...msg, sources: sourcesJson }
                      : msg
                  )
                );
              } catch (e) {
                console.error("Error parsing sources:", e);
              }
            } else if (data.startsWith("[ERROR]")) {
              const errMsg = `\n\nError: ${data.slice(7)}`;
              finalAnswer += errMsg;
              setMessages((prev) =>
                prev.map((msg) =>
                  msg.id === assistantMsgId
                    ? { ...msg, content: msg.content + errMsg }
                    : msg
                )
              );
            } else {
              finalAnswer += data;
              setMessages((prev) =>
                prev.map((msg) =>
                  msg.id === assistantMsgId
                    ? { ...msg, content: msg.content + data }
                    : msg
                )
              );
            }
          }
        }
      }
    } catch (err: any) {
      console.warn("[AI Chat] Streaming failed or not supported, falling back to REST endpoint...", err);
      // Fallback: active notebook chat using REST
      try {
        const res = await apiClient.post("/chat/", {
          message: getModePrompt(messageText, mode),
          notebook_id: activeNotebookId,
          history,
        });
        const answer = res.data?.answer ?? res.data?.response ?? String(res.data);
        const sources = res.data?.sources ?? [];
        finalAnswer = answer;

        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMsgId
              ? { ...msg, content: answer, sources }
              : msg
          )
        );
      } catch (fallbackErr: any) {
        const errText = "I encountered an error reaching the backend. Please ensure the server is running and try again.";
        finalAnswer = errText;
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMsgId
              ? { ...msg, content: errText }
              : msg
          )
        );
        console.error("[AI Chat] Fallback REST endpoint failed:", fallbackErr);
      }
    } finally {
      setIsLoading(false);
      if (autoSpeak && finalAnswer) speakText(finalAnswer);
    }
  }, [input, isLoading, messages, mode, autoSpeak, speakText]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  };

  // ── format assistant message ──────────────────────────────
  const parseInlineStyles = (inputText: string) => {
    if (!inputText) return "";
    // First split by **...**
    const parts = inputText.split(/(\*\*.*?\*\*)/g);
    return parts.map((part, index) => {
      if (part.startsWith("**") && part.endsWith("**")) {
        return (
          <strong key={index} className="font-bold text-white">
            {part.slice(2, -2).replace(/[*#]/g, "")}
          </strong>
        );
      }
      // Split by *...*
      const subParts = part.split(/(\*.*?\*)/g);
      return subParts.map((subPart, subIndex) => {
        if (subPart.startsWith("*") && subPart.endsWith("*")) {
          return (
            <em key={`${index}-${subIndex}`} className="text-foreground/95 italic">
              {subPart.slice(1, -1).replace(/[*#]/g, "")}
            </em>
          );
        }
        // Split by `...`
        const codeParts = subPart.split(/(`.*?`)/g);
        return codeParts.map((codePart, codeIndex) => {
          if (codePart.startsWith("`") && codePart.endsWith("`")) {
            return (
              <code key={`${index}-${subIndex}-${codeIndex}`} className="px-1.5 py-0.5 rounded bg-white/10 font-mono text-purple-300 text-xs">
                {codePart.slice(1, -1)}
              </code>
            );
          }
          // Clean plain text leaves of any stray asterisks or hashtags
          return codePart.replace(/[*#]/g, "");
        });
      });
    });
  };

  const formatMessage = (text: string) => {
    if (!text) return null;
    return text.split("\n").map((line, i) => {
      const t = line.trim();
      if (!t) return <div key={i} className="h-2" />;

      // horizontal line rule
      if (/^([-*_]\s*){3,}$/.test(t)) {
        return <hr key={i} className="my-4 border-t border-white/10" />;
      }

      // markdown headers (supports # to ######, checked first to avoid colon clashes)
      const headerMatch = t.match(/^(#{1,6})\s+(.*)$/);
      if (headerMatch) {
        const level = headerMatch[1].length;
        let headerText = headerMatch[2].trim();
        if (headerText.endsWith(":")) {
          headerText = headerText.slice(0, -1).trim();
        }
        const sizeClass = level === 1 ? "text-lg font-bold text-white mt-4 mb-1" :
                          level === 2 ? "text-base font-bold text-white mt-4 mb-1" :
                          "text-sm font-semibold text-white/95 mt-3 mb-1";
        return (
          <div key={i} className={sizeClass}>
            {parseInlineStyles(headerText)}
          </div>
        );
      }

      // numbered list
      if (/^\d+\./.test(t)) {
        const num = t.match(/^\d+\./)?.[0];
        return (
          <div key={i} className="flex gap-2.5 my-1">
            <span className="text-blue-400 font-semibold shrink-0 w-5 text-right">{num}</span>
            <span className="text-foreground/90 leading-relaxed">
              {parseInlineStyles(t.replace(/^\d+\.\s*/, ""))}
            </span>
          </div>
        );
      }

      // bullet points (supports dash, dot, and asterisk)
      if (t.startsWith("- ") || t.startsWith("• ") || t.startsWith("* ")) {
        return (
          <div key={i} className="flex gap-2.5 my-1 ml-1">
            <span className="text-purple-400 shrink-0 mt-1">▸</span>
            <span className="text-foreground/90 leading-relaxed">
              {parseInlineStyles(t.slice(2))}
            </span>
          </div>
        );
      }

      // section header (ends with colon, short)
      if (t.endsWith(":") && t.length < 70 && !t.includes(".")) {
        return (
          <div key={i} className="font-semibold mt-4 mb-1 text-white/95 text-sm tracking-wide">
            {parseInlineStyles(t)}
          </div>
        );
      }

      return (
        <div key={i} className="my-1 leading-relaxed text-foreground/85">
          {parseInlineStyles(t)}
        </div>
      );
    });
  };

  const clearChat = () => {
    window.speechSynthesis.cancel();
    setIsSpeaking(false);
    setMessages([]);
  };

  const currentMode = modeConfig[mode];

  return (
    <div className="flex flex-col h-full bg-background overflow-hidden selection:bg-blue-500/30 selection:text-white">

      {/* ── Header ── */}
      <div className="shrink-0 flex items-center justify-between px-6 py-3.5
        border-b border-white/8 bg-surface/60 backdrop-blur-xl">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-purple-500/30 to-blue-500/20
            border border-purple-500/20 flex items-center justify-center">
            <Sparkles size={17} className="text-purple-400" />
          </div>
          <div>
            <h1 className="text-[15px] font-bold text-white tracking-tight leading-none">
              AI Research Assistant
            </h1>
            <p className="text-[11px] text-muted-foreground mt-0.5">
              Search across all your notebooks
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {/* TTS toggle */}
          <button
            onClick={() => { setAutoSpeak((v) => !v); if (autoSpeak) stopSpeaking(); }}
            title={autoSpeak ? "Disable auto-speak" : "Enable auto-speak"}
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs border
              transition-all duration-200
              ${autoSpeak
                ? "bg-blue-500/20 border-blue-500/30 text-blue-400"
                : "bg-white/5 border-white/10 text-muted-foreground hover:text-white"}`}
          >
            {autoSpeak ? <Volume2 size={13} /> : <VolumeX size={13} />}
            {autoSpeak ? "Voice On" : "Voice Off"}
          </button>

          {/* Stop speaking */}
          {isSpeaking && (
            <button
              onClick={stopSpeaking}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs
                border bg-red-500/15 border-red-500/30 text-red-400 animate-pulse"
            >
              <StopCircle size={13} />
              Stop
            </button>
          )}

          {/* Clear */}
          {messages.length > 0 && (
            <button
              onClick={clearChat}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs border
                bg-white/5 border-white/10 text-muted-foreground hover:text-rose-400
                hover:bg-rose-500/10 hover:border-rose-500/20 transition-all duration-200"
            >
              <Trash2 size={13} />
              Clear
            </button>
          )}
        </div>
      </div>

      {/* ── Mode Selector ── */}
      <div className="shrink-0 flex items-center gap-2 px-6 py-2.5
        border-b border-white/8 bg-surface/30">
        {(Object.keys(modeConfig) as Mode[]).map((m) => {
          const cfg = modeConfig[m];
          const active = mode === m;
          return (
            <button
              key={m}
              onClick={() => setMode(m)}
              className={`flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs
                border transition-all duration-200 font-medium
                ${active
                  ? `${cfg.activeBg} ${cfg.activeBorder} ${cfg.color} shadow-sm`
                  : "bg-white/5 border-white/8 text-muted-foreground hover:text-white hover:bg-white/8"}`}
            >
              {cfg.icon}
              {cfg.label}
            </button>
          );
        })}
        <span className="ml-3 text-[11px] text-muted-foreground hidden sm:block">
          {currentMode.desc}
        </span>
      </div>

      {/* ── Messages ── */}
      <div className="flex-1 overflow-y-auto px-6 py-5 space-y-5 scroll-smooth">

        {/* Empty state */}
        {messages.length === 0 && (
          <div className="flex flex-col items-center justify-center h-full
            text-center space-y-6 max-w-lg mx-auto">
            <div className={`w-20 h-20 rounded-2xl bg-gradient-to-br ${currentMode.gradient}
              border border-white/10 flex items-center justify-center
              shadow-[0_0_30px_rgba(59,130,246,0.15)]`}>
              <span className={`${currentMode.color}`}>
                <Brain size={40} />
              </span>
            </div>
            <div>
              <h2 className="text-xl font-bold text-white mb-2">
                {emptyStateConfig[mode].title}
              </h2>
              <p className="text-sm text-muted-foreground leading-relaxed max-w-sm">
                {emptyStateConfig[mode].subtitle}
              </p>
            </div>

            {/* Suggestion chips */}
            <div className="w-full space-y-2">
              {SUGGESTIONS[mode].map((s) => (
                <button
                  key={s}
                  onClick={() => sendMessage(s)}
                  className="w-full text-left px-4 py-2.5 rounded-xl
                    bg-white/5 border border-white/8 text-sm text-muted-foreground
                    hover:text-white hover:bg-white/10 hover:border-white/15
                    transition-all duration-200 group flex items-center justify-between"
                >
                  <div className="flex items-center">
                    <span className={`${currentMode.color} mr-2 group-hover:opacity-100 opacity-70`}>
                      ▸
                    </span>
                    <span>{s}</span>
                  </div>
                  <Send size={12} className="opacity-0 group-hover:opacity-60 transition-opacity" />
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Message list */}
        {messages.map((message) => {
          const isUser = message.role === "user";
          const msgMode = (message.mode as Mode) ?? "chat";
          const cfg = modeConfig[msgMode] ?? modeConfig.chat;

          return (
            <div
              key={message.id}
              className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}
            >
              {/* Avatar — assistant */}
              {!isUser && (
                <div className="shrink-0 w-7 h-7 rounded-lg bg-gradient-to-br from-purple-500/30
                  to-blue-500/20 border border-purple-500/20 flex items-center justify-center mt-1">
                  <Sparkles size={13} className="text-purple-400" />
                </div>
              )}

              <div className={`max-w-[82%] ${isUser ? "items-end" : "items-start"} flex flex-col gap-1`}>
                {/* Mode badge on user messages */}
                {isUser && (
                  <span className={`text-[10px] font-medium ${cfg.color} self-end`}>
                    {cfg.label} mode
                  </span>
                )}

                {/* Bubble */}
                <div className={`rounded-2xl px-4 py-3 text-sm backdrop-blur-md
                  ${isUser
                    ? "bg-blue-600/20 border border-blue-500/25 text-white rounded-br-md"
                    : "bg-white/5 border border-white/10 rounded-bl-md"}`}
                >
                  {isUser
                    ? <p className="leading-relaxed">{message.content}</p>
                    : <div className="leading-relaxed">{formatMessage(message.content)}</div>
                  }

                  {/* Sources */}
                  {!isUser && msgMode === "research" && message.sources && message.sources.length > 0 && (
                    <div className="mt-3 pt-3 border-t border-white/8 space-y-2">
                      <div className="flex items-center gap-1.5 text-[10px] text-muted-foreground font-medium uppercase tracking-wide">
                        <BookOpen size={10} />
                        Sources
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {message.sources.map((src, i) => {
                          const docName = src.document_name || src.document_title || `Document (${src.document_id?.slice(0, 8)})`;
                          return (
                            <div key={i} className="flex items-center gap-1 px-2.5 py-1 rounded bg-white/5 border border-white/10 text-xs text-blue-400 shadow-sm" title={src.chunk_preview || docName}>
                              <span className="shrink-0 text-[10px]">📄</span>
                              <span className="leading-snug max-w-[200px] truncate font-medium">
                                {src.notebook_name && <span className="text-white/40">{src.notebook_name} › </span>}
                                {docName}
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Read aloud button */}
                  {!isUser && (
                    <button
                      onClick={() => {
                        if (isSpeaking) {
                          stopSpeaking();
                        } else {
                          autoSpeak
                            ? stopSpeaking()
                            : (() => {
                                setAutoSpeak(true);
                                setTimeout(() => speakText(message.content), 50);
                              })();
                          // Always speak this one message regardless of autoSpeak state
                          window.speechSynthesis.cancel();
                          const utt = new SpeechSynthesisUtterance(
                            message.content.replace(/#{1,6}\s/g,"").replace(/\*+/g,"")
                          );
                          utt.rate = 1.05;
                          const voices = window.speechSynthesis.getVoices();
                          const pref = voices.find((v) => v.lang.startsWith("en"));
                          if (pref) utt.voice = pref;
                          utt.onstart = () => setIsSpeaking(true);
                          utt.onend = () => setIsSpeaking(false);
                          utt.onerror = () => setIsSpeaking(false);
                          window.speechSynthesis.speak(utt);
                        }
                      }}
                      className="mt-2 text-[11px] text-muted-foreground hover:text-blue-400
                        transition-colors flex items-center gap-1"
                    >
                      {isSpeaking ? <StopCircle size={11} /> : <Volume2 size={11} />}
                      {isSpeaking ? "Stop reading" : "Read aloud"}
                    </button>
                  )}
                </div>

                {/* Timestamp */}
                {message.timestamp && (
                  <span className="text-[10px] text-muted-foreground/50 px-1">
                    {message.timestamp.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                  </span>
                )}
              </div>

              {/* Avatar — user */}
              {isUser && (
                <div className="shrink-0 w-7 h-7 rounded-lg bg-blue-500/20
                  border border-blue-500/20 flex items-center justify-center mt-1 text-[10px]
                  font-bold text-blue-400">
                  U
                </div>
              )}
            </div>
          );
        })}

        {/* Typing indicator */}
        {isLoading && (
          <div className="flex gap-3 justify-start">
            <div className="shrink-0 w-7 h-7 rounded-lg bg-gradient-to-br from-purple-500/30
              to-blue-500/20 border border-purple-500/20 flex items-center justify-center">
              <Sparkles size={13} className="text-purple-400" />
            </div>
            <div className="bg-white/5 border border-white/10 rounded-2xl rounded-bl-md px-4 py-3">
              <div className="flex gap-1.5 items-center h-4">
                {[0, 150, 300].map((delay) => (
                  <div
                    key={delay}
                    className="w-1.5 h-1.5 bg-blue-400 rounded-full animate-bounce"
                    style={{ animationDelay: `${delay}ms` }}
                  />
                ))}
              </div>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* ── Input Bar ── */}
      <div className="shrink-0 px-6 py-4 border-t border-white/8 bg-surface/60 backdrop-blur-xl">
        <div className="flex gap-2.5 items-end max-w-4xl mx-auto">

          {/* Mic Button */}
          <button
            onClick={isListening ? stopListening : startListening}
            disabled={!recognitionRef.current}
            title={isListening ? "Stop listening" : "Start voice input"}
            className={`shrink-0 w-11 h-11 rounded-xl flex items-center justify-center
              transition-all duration-200 border
              ${isListening
                ? "bg-red-500 border-red-400 text-white shadow-[0_0_20px_rgba(239,68,68,0.4)] animate-pulse"
                : recognitionRef.current
                  ? "bg-white/8 border-white/10 text-muted-foreground hover:text-white hover:bg-white/15 hover:border-white/20"
                  : "bg-white/5 border-white/8 text-white/20 cursor-not-allowed"}`}
          >
            {isListening ? <MicOff size={18} /> : <Mic size={18} />}
          </button>

          {/* Textarea */}
          <div className="flex-1 relative">
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isLoading}
              placeholder={
                isListening
                  ? "🎙 Listening… speak clearly"
                  : `Message in ${currentMode.label} mode… (Enter to send)`
              }
              rows={1}
              className="w-full bg-white/6 border border-white/10 rounded-xl px-4 py-3
                text-sm text-white placeholder:text-muted-foreground/60
                resize-none focus:outline-none focus:border-blue-500/50
                focus:bg-white/8 transition-all duration-200 leading-relaxed
                disabled:opacity-50"
              style={{ minHeight: "44px", maxHeight: "120px" }}
            />
          </div>

          {/* Send */}
          <button
            onClick={() => sendMessage()}
            disabled={!input.trim() || isLoading}
            className="shrink-0 w-11 h-11 rounded-xl bg-blue-600 text-white
              flex items-center justify-center hover:bg-blue-500
              active:scale-95 transition-all duration-200 border border-blue-400/30
              disabled:opacity-40 disabled:cursor-not-allowed
              shadow-[0_0_20px_rgba(59,130,246,0.3)] hover:shadow-[0_0_25px_rgba(59,130,246,0.5)]"
          >
            <Send size={17} />
          </button>
        </div>

        {/* Listening / Status Indicators */}
        <div className="max-w-4xl mx-auto flex items-center justify-between mt-2 px-1">
          <div>
            {isListening && (
              <div className="flex items-center gap-1.5 text-xs text-red-400 animate-pulse">
                <div className="w-1.5 h-1.5 bg-red-500 rounded-full" />
                Listening...
              </div>
            )}
          </div>
          
          <p className="text-[10px] text-muted-foreground/45 text-right">
            Enter to send · Shift+Enter for new line · Click mic for voice
          </p>
        </div>
      </div>
    </div>
  );
}
