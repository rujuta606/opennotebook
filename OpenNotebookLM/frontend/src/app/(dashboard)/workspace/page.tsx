"use client";

import { useState, useRef, useEffect } from "react";
import { GlassCard } from "@/components/ui/GlassCard";
import { AnimatedButton } from "@/components/ui/AnimatedButton";
import { 
  FileText, Search, Folder, Plus, Bot, ArrowUpRight, 
  Paperclip, Mic, Send, Network, Loader2, Sparkles, X, LayoutTemplate,
  Trash2, CheckCircle2, XCircle, AlertCircle, Check
} from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { cn } from "@/lib/utils";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { fetchDocuments, uploadDocument, Document, sendChatMessage, ChatMessage, deleteDocument, addYoutubeVideo, getNotebooks, deleteNotebook, pasteText as apiPasteText } from "@/lib/api";

export default function WorkspacePage() {
  const queryClient = useQueryClient();
  const [isTyping, setIsTyping] = useState(false);
  const [showGraph, setShowGraph] = useState(true);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  // Chat integration state and handlers
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [inputValue, setInputValue] = useState("");
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const hasManuallySelected = useRef(false);
  const [youtubeUrl, setYoutubeUrl] = useState("");
  const [isAddingVideo, setIsAddingVideo] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [pasteTitle, setPasteTitle] = useState("");
  const [isPastingText, setIsPastingText] = useState(false);
  const [showPastePanel, setShowPastePanel] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [uploadingFileName, setUploadingFileName] = useState<string>("");
  const [uploadingFileMB, setUploadingFileMB] = useState<string>("");
  const [notebookId, setNotebookId] = useState<string>("c0000000-0000-0000-0000-000000000000");
  // Live elapsed timer for processing documents
  const [elapsedSeconds, setElapsedSeconds] = useState<Record<string, number>>({});

  // Sync active notebook ID from localStorage
  useEffect(() => {
    const handleNotebookChange = () => {
      const activeId = localStorage.getItem("activeNotebookId");
      if (activeId) {
        setNotebookId(activeId);
        // Clear chat messages and selected documents when notebook changes
        setMessages([]);
        setSelectedDocIds([]);
        hasManuallySelected.current = false;
      }
    };

    window.addEventListener("notebookChanged", handleNotebookChange);

    // Initialize on mount
    const activeId = localStorage.getItem("activeNotebookId");
    if (activeId) {
      setNotebookId(activeId);
    }

    return () => {
      window.removeEventListener("notebookChanged", handleNotebookChange);
    };
  }, []);

  // Fetch notebooks to display current name in header
  const { data: notebooks = [] } = useQuery({
    queryKey: ["notebooks"],
    queryFn: () => getNotebooks(),
  });

  const activeNotebook = notebooks.find((nb) => nb.id === notebookId);
  const notebookName = activeNotebook ? activeNotebook.name : "Quantum Mechanics & Superconductors";

  const handleDeleteNotebook = async () => {
    if (!notebookId) return;
    if (notebookId === "c0000000-0000-0000-0000-000000000000" || notebookId === "default_workspace_id" || notebookId === "nb-1") {
      alert("The default notebook cannot be deleted.");
      return;
    }
    if (!confirm("Are you sure you want to delete this notebook and all of its documents? This action cannot be undone.")) {
      return;
    }
    try {
      await deleteNotebook(notebookId);
      // Find remaining notebooks to switch to
      const remaining = notebooks.filter(nb => nb.id !== notebookId);
      if (remaining.length > 0) {
        localStorage.setItem("activeNotebookId", remaining[0].id);
      } else {
        localStorage.setItem("activeNotebookId", "c0000000-0000-0000-0000-000000000000");
      }
      window.dispatchEvent(new Event("notebookChanged"));
      queryClient.invalidateQueries({ queryKey: ["notebooks"] });
    } catch (err) {
      console.error("Failed to delete notebook", err);
    }
  };

  const handleSendMessage = async () => {
    if (!inputValue.trim()) return;
    const userMsg: ChatMessage = { role: "user", content: inputValue.trim() };
    const updatedMessages = [...messages, userMsg];
    setMessages(updatedMessages);
    setInputValue("");
    setIsTyping(true);
    
    try {
      const response = await sendChatMessage(updatedMessages, notebookId, selectedDocIds);
      setMessages(prev => [...prev, { role: "assistant", content: response.answer }]);
    } catch (err) {
      console.error(err);
    } finally {
      setIsTyping(false);
    }
  };

  const handleClearChat = () => {
    setMessages([]);
  };

  const handleDeleteMessage = (index: number) => {
    setMessages(prev => prev.filter((_, idx) => idx !== index));
  };

  // Documents query — adaptive polling interval.
  // refetchInterval as a function receives the latest query data so it's always fresh.
  const { data: documents = [], isLoading: isLoadingDocuments } = useQuery({
    queryKey: ['documents', notebookId],
    queryFn: () => fetchDocuments(notebookId),
    refetchInterval: (query) => {
      const docs = query.state.data ?? [];
      const anyProcessing = docs.some(
        (d: Document) => d.status === "pending" || d.status === "processing" || d.status === "indexing"
      );
      // 2 s while anything is in-flight, 8 s when all done — no page refresh ever needed
      return anyProcessing || uploadProgress !== null ? 2000 : 8000;
    },
  });

  // Derived flag — used by the upload progress bar and document list
  const hasProcessingDocs = documents.some(
    (d: Document) => d.status === "pending" || d.status === "processing" || d.status === "indexing"
  );

  // Stable primitive key — only changes when docs are actually added, removed, or change status.
  // Must be declared HERE (after useQuery) so every hook below can safely reference it.
  const docsKey = documents.map((d: Document) => d.id + ":" + d.status).join(",");

  // Live elapsed timer — ticks every second for any doc that is still processing
  useEffect(() => {
    const processingIds = documents
      .filter((d: Document) => d.status === "pending" || d.status === "processing" || d.status === "indexing")
      .map((d: Document) => d.id);

    if (processingIds.length === 0) {
      setElapsedSeconds({});
      return;
    }

    const interval = setInterval(() => {
      setElapsedSeconds(prev => {
        const next = { ...prev };
        processingIds.forEach(id => { next[id] = (next[id] ?? 0) + 1; });
        Object.keys(next).forEach(id => { if (!processingIds.includes(id)) delete next[id]; });
        return next;
      });
    }, 1000);

    return () => clearInterval(interval);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docsKey]);


  const uploadMutation = useMutation({
    mutationFn: (file: File) => uploadDocument(file, notebookId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['documents', notebookId] });
      queryClient.invalidateQueries({ queryKey: ['allDocuments'] });
    },
    onError: (error) => {
      console.error("Upload failed", error);
      queryClient.invalidateQueries({ queryKey: ['documents', notebookId] });
    }
  });

  const deleteDocMutation = useMutation({
    mutationFn: (documentId: string) => deleteDocument(documentId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['documents', notebookId] });
      queryClient.invalidateQueries({ queryKey: ['allDocuments'] });
    },
    onError: (error) => {
      console.error("Delete document failed", error);
    }
  });

  const handleDeleteDocument = (e: React.MouseEvent, docId: string) => {
    e.stopPropagation();
    deleteDocMutation.mutate(docId);
  };

  const toggleDocumentSelection = (docId: string, status: string) => {
    const isCompletedStatus = status === "completed" || status === "done";
    if (!isCompletedStatus) return; // Allow selecting only vectorized documents
    hasManuallySelected.current = true;
    setSelectedDocIds(prev => {
      if (prev.includes(docId)) {
        return prev.filter(id => id !== docId);
      } else {
        return [...prev, docId];
      }
    });
  };

  const handleSelectAllDocs = () => {
    hasManuallySelected.current = true;
    const completedIds = documents
      .filter((d: Document) => d.status === "completed" || d.status === "done")
      .map((d: Document) => d.id);
    setSelectedDocIds(completedIds);
  };

  const handleDeselectAllDocs = () => {
    hasManuallySelected.current = true;
    setSelectedDocIds([]);
  };



  useEffect(() => {
    if (documents.length === 0) {
      setSelectedDocIds([]);
      return;
    }

    const allIds = new Set(documents.map((d: Document) => d.id));
    const completedIds = documents
      .filter((d: Document) => d.status === "completed" || d.status === "done")
      .map((d: Document) => d.id);

    setSelectedDocIds(prev => {
      // Remove IDs that no longer exist in the document list
      const validPrev = prev.filter(id => allIds.has(id));

      // If user hasn't made a manual selection yet and nothing is selected,
      // default to all completed documents
      if (!hasManuallySelected.current && validPrev.length === 0) {
        return completedIds;
      }

      // Only update if something was actually pruned (deleted doc)
      // to avoid a spurious state update that would restart the loop
      if (validPrev.length === prev.length) {
        return prev; // Nothing removed — keep the exact same reference
      }

      return validPrev;
    });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [docsKey]); // stable string — never a new reference on the same data


  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadProgress(0);
    setUploadingFileName(file.name);
    setUploadingFileMB((file.size / 1024 / 1024).toFixed(1));
    try {
      await uploadDocument(file, notebookId, (pct) => setUploadProgress(pct));
      queryClient.invalidateQueries({ queryKey: ['documents', notebookId] });
      queryClient.invalidateQueries({ queryKey: ['allDocuments'] });
    } catch (err) {
      console.error("Upload failed", err);
    } finally {
      setUploadProgress(null);
      setUploadingFileName("");
      setUploadingFileMB("");
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleAddYoutubeVideo = async () => {
    if (!youtubeUrl.trim()) return;
    setIsAddingVideo(true);
    try {
      await addYoutubeVideo(youtubeUrl.trim(), notebookId);
      setYoutubeUrl("");
      // Refresh documents
      queryClient.invalidateQueries({ queryKey: ['documents', notebookId] });
      queryClient.invalidateQueries({ queryKey: ['allDocuments'] });
    } catch (err) {
      console.error("Failed to add YouTube video:", err);
    } finally {
      setIsAddingVideo(false);
    }
  };

  const handlePasteText = async () => {
    if (!pasteText.trim() || isPastingText) return;
    setIsPastingText(true);
    try {
      await apiPasteText(
        pasteText,
        pasteTitle || "Pasted Text",
        notebookId
      );
      setPasteText("");
      setPasteTitle("");
      setShowPastePanel(false);
      queryClient.invalidateQueries({ queryKey: ['documents', notebookId] });
      queryClient.invalidateQueries({ queryKey: ['allDocuments'] });
    } catch (error) {
      console.error("Failed to paste text:", error);
    } finally {
      setIsPastingText(false);
    }
  };

  useEffect(() => {
    // Auto-resize textarea
    const handleInput = () => {
      if (textareaRef.current) {
        textareaRef.current.style.height = 'auto';
        textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
      }
    };
    
    const ta = textareaRef.current;
    if (ta) ta.addEventListener('input', handleInput);
    return () => { if (ta) ta.removeEventListener('input', handleInput); };
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      chatEndRef.current?.scrollIntoView({ behavior: "auto" });
    }, 50);
    return () => clearTimeout(timer);
  }, [messages, isTyping]);

  return (
    <div className="flex h-[calc(100vh-64px)] overflow-hidden w-full bg-background relative selection:bg-primary/30 selection:text-primary">
      
      {/* Left Pane: Document Explorer */}
      <div className="w-[300px] flex-shrink-0 border-r border-white/10 bg-surface/30 backdrop-blur-md flex flex-col hidden lg:flex">
        <div className="p-4 border-b border-white/10 flex items-center justify-between overflow-hidden">
          <div className="flex flex-col overflow-hidden max-w-[70%]">
            <h3 className="font-display font-semibold text-sm truncate flex items-center gap-1.5" title={notebookName}>
              📁 {notebookName}
            </h3>
            <span className="text-[10px] text-muted-foreground font-mono">
              {documents.length} document{documents.length !== 1 ? "s" : ""}
            </span>
          </div>
          <div className="flex items-center gap-1 shrink-0">
            {notebookId !== "c0000000-0000-0000-0000-000000000000" && notebookId !== "default_workspace_id" && notebookId !== "nb-1" && (
              <AnimatedButton 
                variant="ghost" 
                size="icon" 
                className="h-8 w-8 text-muted-foreground hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
                onClick={handleDeleteNotebook}
                title="Delete this notebook"
              >
                <Trash2 className="w-4 h-4" />
              </AnimatedButton>
            )}
            <AnimatedButton 
              variant="ghost" 
              size="icon" 
              className="h-8 w-8 text-primary"
              onClick={() => fileInputRef.current?.click()}
              title="Add document"
            >
              <Plus className="w-4 h-4" />
            </AnimatedButton>
          </div>
        </div>

        <div className="p-4 flex-1 overflow-y-auto no-scrollbar space-y-6">

          {/* Files */}
          <div>
            <div className="text-xs font-mono text-muted-foreground mb-3 px-2 uppercase tracking-wider flex items-center justify-between">
              <span>Vectorized Documents</span>
              {selectedDocIds.length > 0 && (
                <span className="text-[10px] text-primary font-bold">
                  {selectedDocIds.length} active
                </span>
              )}
            </div>

            {/* Selection Helpers */}
            {documents.some((d: Document) => d.status === "completed" || d.status === "done") && (
              <div className="flex gap-2 mb-3 px-2">
                <button 
                  onClick={handleSelectAllDocs}
                  className="text-[10px] font-medium text-primary/80 hover:text-primary transition-colors bg-primary/5 hover:bg-primary/10 border border-primary/20 px-2 py-0.5 rounded-md"
                >
                  Select All
                </button>
                <button 
                  onClick={handleDeselectAllDocs}
                  className="text-[10px] font-medium text-muted-foreground hover:text-foreground transition-colors bg-white/5 hover:bg-white/10 border border-white/10 px-2 py-0.5 rounded-md"
                >
                  Deselect All
                </button>
              </div>
            )}

            <div className="space-y-2">
              {isLoadingDocuments ? (
                <div className="text-center text-xs text-muted-foreground py-4 flex items-center justify-center gap-2">
                  <Loader2 className="w-3.5 h-3.5 text-primary animate-spin" />
                  Loading...
                </div>
              ) : documents.length === 0 ? (
                <div className="text-center text-xs text-muted-foreground py-4">No documents yet.</div>
              ) : (
                documents.map((doc: Document) => {
                  const isSelected = selectedDocIds.includes(doc.id);
                  const isCompleted = doc.status === "completed" || doc.status === "done";
                  const isPending = doc.status === "pending" || doc.status === "processing" || doc.status === "indexing";
                  const isFailed = doc.status === "failed" || doc.status === "error";

                  return (
                    <div 
                      key={doc.id} 
                      onClick={() => toggleDocumentSelection(doc.id, doc.status)}
                      className={cn(
                        "flex items-start gap-3 p-3 rounded-xl border transition-all group relative cursor-pointer",
                        isCompleted 
                          ? isSelected 
                            ? "border-primary/35 bg-primary/10 shadow-[0_0_12px_rgba(192,193,255,0.05)]" 
                            : "border-transparent hover:bg-white/5"
                          : "border-transparent opacity-60 cursor-not-allowed"
                      )}
                    >
                      {/* Selection checkbox for completed documents */}
                      {isCompleted && (
                        <div className={cn(
                          "w-4 h-4 rounded border flex items-center justify-center mt-0.5 transition-all flex-shrink-0",
                          isSelected 
                            ? "border-primary bg-primary text-primary-foreground" 
                            : "border-white/20 hover:border-primary/50"
                        )}>
                          {isSelected && <Check className="w-3 h-3 stroke-[3]" />}
                        </div>
                      )}

                      {!isCompleted && (
                        <div className="w-4 h-4 mt-0.5 flex items-center justify-center flex-shrink-0">
                          {isPending && <Loader2 className="w-3.5 h-3.5 text-amber-400 animate-spin" />}
                          {isFailed && <XCircle className="w-3.5 h-3.5 text-rose-500" />}
                        </div>
                      )}

                      <div className="overflow-hidden flex-1 min-w-0 pr-6">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <p className={cn(
                            "text-sm font-medium truncate transition-colors",
                            isSelected ? "text-foreground font-semibold" : "text-muted-foreground group-hover:text-foreground"
                          )}>
                            {doc.file_name}
                          </p>
                          {isPending && <Loader2 className="w-3.5 h-3.5 text-amber-500 animate-spin flex-shrink-0" />}
                          {isCompleted && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 flex-shrink-0" />}
                          {isFailed && <XCircle className="w-3.5 h-3.5 text-rose-500 flex-shrink-0" />}
                        </div>
                        <div className="flex items-center gap-2 mt-1">
                          <span className={cn(
                            "text-[9px] px-1.5 py-0.5 rounded border uppercase tracking-wider font-mono flex items-center gap-1",
                            isPending && "bg-amber-400/10 border-amber-400/20 text-amber-400",
                            isCompleted && "bg-emerald-500/10 border-emerald-500/20 text-emerald-400",
                            isFailed && "bg-rose-500/10 border-rose-500/20 text-rose-400"
                          )}>
                            {isCompleted && <CheckCircle2 className="w-2.5 h-2.5 inline" />}
                            {isPending && <Loader2 className="w-2.5 h-2.5 inline animate-spin" />}
                            {isFailed && <XCircle className="w-2.5 h-2.5 inline" />}
                            {doc.status}
                          </span>
                        </div>
                      </div>

                      {/* Trash Button */}
                      <button
                        onClick={(e) => handleDeleteDocument(e, doc.id)}
                        className="absolute right-2 top-2.5 p-1.5 rounded-lg text-muted-foreground hover:text-rose-400 hover:bg-rose-500/10 opacity-30 hover:opacity-100 group-hover:opacity-80 transition-all"
                        title="Delete source"
                      >
                        {deleteDocMutation.isPending && deleteDocMutation.variables === doc.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Trash2 className="w-3.5 h-3.5" />
                        )}
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>

        {/* Upload Zone */}
        <div className="p-4 border-t border-white/10">
          {/* Paste Text Section */}
          <div className="mb-4">
            {!showPastePanel ? (
              <button
                onClick={() => setShowPastePanel(true)}
                className="w-full flex items-center justify-between border border-white/10 hover:border-primary/30 rounded-xl p-3 bg-surface/40 hover:bg-surface/60 transition-all text-left text-xs font-mono text-muted-foreground hover:text-foreground cursor-pointer uppercase tracking-wider"
              >
                <span className="flex items-center gap-1.5">📋 Paste Text</span>
                <span className="text-[10px] text-primary/60 font-sans normal-case font-medium">Expand</span>
              </button>
            ) : (
              <div className="p-3 bg-surface/60 border border-white/10 rounded-xl space-y-3">
                <div className="flex justify-between items-center">
                  <span className="text-xs font-mono text-muted-foreground uppercase tracking-wider flex items-center gap-1.5">
                    📋 Paste Text
                  </span>
                  <button 
                    onClick={() => setShowPastePanel(false)}
                    className="text-muted-foreground hover:text-foreground transition-colors"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
                
                <input
                  type="text"
                  value={pasteTitle}
                  onChange={(e) => setPasteTitle(e.target.value)}
                  placeholder="Give it a title..."
                  className="w-full bg-surface border border-white/10 rounded-xl px-3 py-2 text-sm outline-none text-foreground placeholder:text-muted-foreground focus:border-primary/50 transition-colors"
                />

                <textarea
                  rows={6}
                  value={pasteText}
                  onChange={(e) => setPasteText(e.target.value)}
                  placeholder="Paste any text here — articles, notes, research papers, code..."
                  className="w-full bg-surface border border-white/10 rounded-xl px-3 py-2 text-sm outline-none text-foreground placeholder:text-muted-foreground focus:border-primary/50 transition-colors resize-none"
                />

                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-mono text-muted-foreground">
                    {pasteText.length.toLocaleString()} chars
                  </span>
                  <div className="flex gap-2">
                    <button
                      onClick={() => {
                        setPasteText("");
                        setPasteTitle("");
                        setShowPastePanel(false);
                      }}
                      className="px-2.5 py-1.5 text-xs text-muted-foreground hover:text-foreground transition-colors rounded-lg border border-white/5 hover:bg-white/5"
                    >
                      Cancel
                    </button>
                    <AnimatedButton
                      variant="primary"
                      size="sm"
                      className="px-3 text-xs"
                      onClick={handlePasteText}
                      disabled={isPastingText || !pasteText.trim()}
                    >
                      {isPastingText ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        "Add Text"
                      )}
                    </AnimatedButton>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* YouTube Video Ingestion */}
          <div className="mb-4">
            <label className="text-xs font-mono text-muted-foreground mb-2 block uppercase tracking-wider flex items-center gap-1.5">
              <span>▶️ YouTube Video</span>
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={youtubeUrl}
                onChange={(e) => setYoutubeUrl(e.target.value)}
                placeholder="Paste YouTube URL..."
                className="flex-1 bg-surface border border-white/10 rounded-xl px-3 py-2 text-sm outline-none text-foreground placeholder:text-muted-foreground focus:border-primary/50 transition-colors"
              />
              <AnimatedButton
                variant="primary"
                size="sm"
                className="px-3 text-xs"
                onClick={handleAddYoutubeVideo}
                disabled={isAddingVideo || !youtubeUrl.trim()}
              >
                {isAddingVideo ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  "Add Video"
                )}
              </AnimatedButton>
            </div>
          </div>

          <input 
            type="file" 
            ref={fileInputRef} 
            onChange={handleFileUpload} 
            className="hidden" 
          />
          <div 
            onClick={() => uploadProgress === null && fileInputRef.current?.click()}
            className={cn(
              "border border-dashed rounded-xl p-4 text-center transition-all",
              uploadProgress !== null
                ? "border-primary/60 bg-primary/10 cursor-default"
                : "border-white/20 cursor-pointer hover:border-primary/50 hover:bg-primary/5"
            )}
          >
            {uploadProgress !== null ? (
              <div className="space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-primary font-medium">Uploading...</span>
                  <span className="text-primary font-semibold">{uploadProgress}%</span>
                </div>
                <div className="w-full bg-white/10 rounded-full h-1.5 overflow-hidden">
                  <div
                    className="h-full bg-primary rounded-full transition-all duration-300"
                    style={{ width: `${uploadProgress}%` }}
                  />
                </div>
                <p className="text-xs text-muted-foreground">
                  {uploadProgress < 100 ? "Transferring file..." : "Processing in background..."}
                </p>
              </div>
            ) : (
              <>
                <div className="w-8 h-8 rounded-full bg-surface border border-white/10 flex items-center justify-center mx-auto mb-2">
                  <Plus className="w-4 h-4 text-muted-foreground" />
                </div>
                <span className="text-xs text-muted-foreground">Drop files or click to add</span>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Center Pane: AI Chat */}
      <div className="flex-1 flex flex-col relative bg-gradient-to-b from-transparent to-surface/20 min-w-0">
        
        {/* Header Controls */}
        <div className="absolute top-0 inset-x-0 p-4 flex justify-end z-20 pointer-events-none">
          <div className="pointer-events-auto flex gap-2">
            {messages.length > 0 && (
              <AnimatedButton 
                variant="outline" 
                size="sm" 
                className="h-8 bg-surface/80 hover:bg-rose-500/10 hover:text-rose-400 hover:border-rose-500/30 backdrop-blur-md"
                onClick={handleClearChat}
              >
                <Trash2 className="w-4 h-4 mr-2" />
                Clear Chat
              </AnimatedButton>
            )}
            <AnimatedButton 
              variant="outline" 
              size="sm" 
              className={cn("h-8 bg-surface backdrop-blur-md", showGraph && "border-primary text-primary")}
              onClick={() => setShowGraph(!showGraph)}
            >
              <Network className="w-4 h-4 mr-2" />
              Graph View
            </AnimatedButton>
          </div>
        </div>

        {/* Chat History */}
        <div className="flex-1 overflow-y-auto no-scrollbar p-4 md:p-8 pt-16 pb-32 space-y-8 scroll-smooth">
          
          {messages.map((msg, index) => (
            <div key={index} className={cn("max-w-3xl mx-auto flex gap-4 relative group", msg.role === "user" && "flex-row-reverse")}>
              <div className={cn(
                "w-10 h-10 rounded-full flex-shrink-0 flex items-center justify-center",
                msg.role === "assistant" 
                  ? "bg-primary/20 border border-primary/30 shadow-[0_0_15px_rgba(192,193,255,0.2)]" 
                  : "border border-white/10 overflow-hidden"
              )}>
                {msg.role === "assistant" ? (
                  <Bot className="w-5 h-5 text-primary" />
                ) : (
                  <img src="https://lh3.googleusercontent.com/aida-public/AB6AXuCOUGMDJ6qCRZjYEyz3UTTpLJMFJCHxh62pB8ZY9BFwguOM5ynLuFPOxP_DsoXJVSi5uOZNrxP0mBTH-FECu6qxtxYvTP-BJGZvC_JWH7-hr2Sri-qH0XysODmZwDgzL3kgygpderG7VwCvG9fs8_xDShaHpkD0kSkxxc1kx7dXeStdkfkaQaj1VYwTFpTEXEQjwZbCW9ZyOI-BKVdXiAep68fE_nMt4plDsY44OL0PgXdDtuD-zwntQHcG9e5JzXPARThJzG8YFVAS" alt="User" />
                )}
              </div>
              
              {msg.role === "assistant" ? (
                <GlassCard className="rounded-tl-none p-5 max-w-[85%] border-primary/20 pr-12 relative" hoverEffect={false}>
                  <p className="text-[15px] leading-relaxed text-foreground/90 whitespace-pre-wrap">
                    {msg.content}
                  </p>
                  <button
                    onClick={() => handleDeleteMessage(index)}
                    className="absolute right-3 top-3 p-1.5 rounded-lg text-muted-foreground hover:text-rose-400 hover:bg-rose-500/10 opacity-0 group-hover:opacity-100 transition-all"
                    title="Delete message"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </GlassCard>
              ) : (
                <div className="bg-surface-hover border border-white/10 rounded-2xl rounded-tr-none p-5 max-w-[85%] pr-12 relative">
                  <p className="text-[15px] leading-relaxed text-foreground whitespace-pre-wrap">
                    {msg.content}
                  </p>
                  <button
                    onClick={() => handleDeleteMessage(index)}
                    className="absolute right-3 top-3 p-1.5 rounded-lg text-muted-foreground hover:text-rose-400 hover:bg-rose-500/10 opacity-0 group-hover:opacity-100 transition-all"
                    title="Delete message"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              )}
            </div>
          ))}

          {/* Typing Indicator */}
          <AnimatePresence>
            {isTyping && (
              <motion.div 
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.9 }}
                className="max-w-3xl mx-auto flex gap-4"
              >
                <div className="w-10 h-10 rounded-full flex-shrink-0 bg-primary/20 border border-primary/30 flex items-center justify-center">
                  <Bot className="w-5 h-5 text-primary" />
                </div>
                <div className="glass rounded-2xl rounded-tl-none py-4 px-6 flex items-center gap-2">
                  <motion.div animate={{ y: [0, -5, 0] }} transition={{ duration: 0.6, repeat: Infinity }} className="w-2 h-2 rounded-full bg-primary/60" />
                  <motion.div animate={{ y: [0, -5, 0] }} transition={{ duration: 0.6, delay: 0.2, repeat: Infinity }} className="w-2 h-2 rounded-full bg-primary/60" />
                  <motion.div animate={{ y: [0, -5, 0] }} transition={{ duration: 0.6, delay: 0.4, repeat: Infinity }} className="w-2 h-2 rounded-full bg-primary/60" />
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          <div className="h-8" />
          <div ref={chatEndRef} />
        </div>

        {/* Input Area */}
        <div className="p-4 md:px-8 md:pb-6 md:pt-4 bg-background/50 border-t border-white/10 backdrop-blur-md relative z-10 flex-shrink-0">
          <div className="max-w-3xl mx-auto relative">

            {/* Selected Sources Context Bar */}
            <div className="mb-2.5 flex flex-col gap-1.5 px-1">
              <div className="flex items-center justify-between text-xs text-muted-foreground font-mono">
                <span className="flex items-center gap-1.5">
                  <Sparkles className="w-3.5 h-3.5 text-primary animate-pulse" />
                  Active Query Context
                </span>
                <span>
                  {selectedDocIds.length > 0 ? (
                    <span className="text-primary font-bold">{selectedDocIds.length} source(s) selected</span>
                  ) : (
                    <span className="text-amber-500 font-bold flex items-center gap-1">
                      <AlertCircle className="w-3 h-3" /> Searching all completed sources
                    </span>
                  )}
                </span>
              </div>

              {selectedDocIds.length > 0 && (
                <div className="flex items-center gap-2 overflow-x-auto no-scrollbar py-1">
                  <AnimatePresence>
                    {selectedDocIds.map(docId => {
                      const doc = documents.find((d: Document) => d.id === docId);
                      if (!doc) return null;
                      return (
                        <motion.div
                          key={docId}
                          initial={{ opacity: 0, scale: 0.8 }}
                          animate={{ opacity: 1, scale: 1 }}
                          exit={{ opacity: 0, scale: 0.8 }}
                          className="flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-primary/10 border border-primary/20 text-xs font-medium text-foreground/90 backdrop-blur-sm flex-shrink-0"
                        >
                          <FileText className="w-3 h-3 text-primary" />
                          <span className="max-w-[120px] truncate">{doc.file_name}</span>
                          <button
                            onClick={() => toggleDocumentSelection(docId, doc.status)}
                            className="p-0.5 rounded-full hover:bg-primary/20 text-muted-foreground hover:text-foreground transition-colors ml-0.5"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </motion.div>
                      );
                    })}
                  </AnimatePresence>
                </div>
              )}
            </div>

            <div className="glass rounded-[24px] p-2 flex items-end gap-2 border-white/20 shadow-2xl focus-within:border-primary/50 transition-colors bg-surface/80">
              <button className="p-3 text-muted-foreground hover:text-foreground transition-colors rounded-xl hover:bg-white/5 mb-0.5">
                <Paperclip className="w-5 h-5" />
              </button>
              
              <textarea
                ref={textareaRef}
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                placeholder="Ask your AI research assistant..."
                className="flex-1 bg-transparent border-none focus:ring-0 text-[15px] resize-none py-3.5 max-h-[200px] outline-none text-foreground placeholder:text-muted-foreground no-scrollbar"
                rows={1}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault();
                    handleSendMessage();
                  }
                }}
              />

              <div className="flex gap-1 mb-0.5 pr-1">
                <button className="p-2 text-muted-foreground hover:text-foreground transition-colors rounded-xl hover:bg-white/5 hidden sm:block">
                  <Mic className="w-5 h-5" />
                </button>
                <AnimatedButton 
                  variant="primary" 
                  size="icon" 
                  className="w-10 h-10 rounded-[14px]"
                  onClick={handleSendMessage}
                >
                  <Send className="w-4 h-4 ml-0.5" />
                </AnimatedButton>
              </div>
            </div>
            <div className="text-center mt-2">
              <span className="text-[10px] text-muted-foreground font-mono">OpenNotebook OS - GPT-4o Enhanced Mode</span>
            </div>
          </div>
        </div>
      </div>

      {/* Right Pane: Graph / Details Panel */}
      <AnimatePresence>
        {showGraph && (
          <motion.div 
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: 350, opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            className="flex-shrink-0 border-l border-white/10 bg-surface/30 backdrop-blur-md hidden xl:flex flex-col relative"
          >
            <div className="p-4 border-b border-white/10 flex items-center justify-between">
              <h3 className="font-display font-semibold flex items-center gap-2">
                <Network className="w-4 h-4 text-primary" /> Semantic Graph
              </h3>
              <button onClick={() => setShowGraph(false)} className="text-muted-foreground hover:text-foreground">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 relative overflow-hidden bg-[#060a14] flex items-center justify-center group cursor-pointer">
              {/* Fake Interactive Graph */}
              <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,rgba(192,193,255,0.1)_0%,transparent_70%)]"></div>
              
              <motion.div animate={{ rotate: 360 }} transition={{ duration: 60, repeat: Infinity, ease: "linear" }} className="relative w-full h-full flex items-center justify-center">
                {/* Central Node */}
                <div className="absolute w-12 h-12 bg-primary/20 border border-primary rounded-full flex items-center justify-center z-20 shadow-[0_0_30px_rgba(192,193,255,0.4)]">
                  <span className="text-xs font-bold text-primary">Wave</span>
                </div>

                {/* Satellite Nodes */}
                <div className="absolute w-8 h-8 bg-accent/20 border border-accent rounded-full flex items-center justify-center translate-x-20 -translate-y-20">
                  <span className="text-[10px] font-bold text-accent">Collapse</span>
                </div>
                <div className="absolute w-6 h-6 bg-secondary/20 border border-secondary rounded-full flex items-center justify-center -translate-x-24 -translate-y-10">
                  <span className="text-[8px] font-bold text-secondary">Bohr</span>
                </div>
                <div className="absolute w-10 h-10 bg-white/10 border border-white/30 rounded-full flex items-center justify-center translate-x-10 translate-y-24">
                  <span className="text-[10px] font-bold text-white/80">Objective</span>
                </div>

                {/* Connecting Lines (SVG) */}
                <svg className="absolute inset-0 w-full h-full pointer-events-none" style={{ filter: 'drop-shadow(0 0 4px rgba(255,255,255,0.3))' }}>
                  <line x1="50%" y1="50%" x2="calc(50% + 5rem)" y2="calc(50% - 5rem)" stroke="rgba(76,215,246,0.3)" strokeWidth="1" />
                  <line x1="50%" y1="50%" x2="calc(50% - 6rem)" y2="calc(50% - 2.5rem)" stroke="rgba(221,183,255,0.3)" strokeWidth="1" />
                  <line x1="50%" y1="50%" x2="calc(50% + 2.5rem)" y2="calc(50% + 6rem)" stroke="rgba(255,255,255,0.2)" strokeWidth="1" strokeDasharray="4 4" />
                </svg>
              </motion.div>

              <div className="absolute bottom-4 inset-x-0 text-center opacity-0 group-hover:opacity-100 transition-opacity">
                <span className="text-xs font-mono bg-black/50 px-3 py-1 rounded-full border border-white/10 backdrop-blur">Click to expand graph</span>
              </div>
            </div>

            <div className="h-1/3 border-t border-white/10 p-4 bg-surface-container overflow-y-auto no-scrollbar">
              <h4 className="text-sm font-bold mb-3 flex items-center gap-2 text-primary">
                <Sparkles className="w-3 h-3" /> Auto-Generated Summary
              </h4>
              <p className="text-xs text-muted-foreground leading-relaxed mb-4">
                {documents.length > 0
                  ? `The semantic graph is initialized with ${documents.length} vectorized document(s). Semantics and vector nodes are fully mapped for interactive reasoning.`
                  : "Upload documents to view the automatically generated semantic mapping graph and structural connections."}
              </p>
              <AnimatedButton variant="outline" size="sm" className="w-full text-xs">
                Export Analysis
              </AnimatedButton>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
      
    </div>
  );
}
