"use client";

import { useState, useEffect } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";
import {
  LayoutDashboard,
  FileEdit,
  Files,
  MessageSquare,
  Mic,
  Network,
  Settings,
  Shield,
  LogOut,
  Plus,
  ChevronDown,
  ChevronRight,
  Folder,
  FolderOpen,
  Trash2,
  Sparkles
} from "lucide-react";
import { AnimatedButton } from "../ui/AnimatedButton";
import { getNotebooks, createNotebook, deleteNotebook, Notebook } from "@/lib/api";

export function Sidebar() {
  const pathname = usePathname();

  const [activeNotebookId, setActiveNotebookId] = useState<string | null>(null);
  const [isCreatingNotebook, setIsCreatingNotebook] = useState(false);
  const [newNotebookName, setNewNotebookName] = useState("");
  
  const [notebooks, setNotebooks] = useState<Notebook[]>([]);
  const [loading, setLoading] = useState(true);

  // Load notebooks from backend using apiClient methods
  const loadNotebooks = async () => {
    try {
      const nbs = await getNotebooks();
      setNotebooks(nbs);
    } catch (err) {
      console.error("Failed to load notebooks", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadNotebooks();
  }, []);

  const handleSelectNotebook = (id: string) => {
    setActiveNotebookId(id);
    localStorage.setItem("activeNotebookId", id);
    window.dispatchEvent(new Event("notebookChanged"));
  };

  // Sync activeNotebookId from localStorage and handle updates
  useEffect(() => {
    const handleEvent = () => {
      const activeId = localStorage.getItem("activeNotebookId");
      if (activeId) {
        setActiveNotebookId(activeId);
      }
    };
    window.addEventListener("notebookChanged", handleEvent);
    
    const activeId = localStorage.getItem("activeNotebookId");
    if (activeId) {
      setActiveNotebookId(activeId);
    } else if (notebooks.length > 0) {
      setActiveNotebookId(notebooks[0].id);
      localStorage.setItem("activeNotebookId", notebooks[0].id);
    }
    
    return () => {
      window.removeEventListener("notebookChanged", handleEvent);
    };
  }, [notebooks]);

  const handleCreateNotebook = async () => {
    if (!newNotebookName.trim()) return;
    try {
      const newNb = await createNotebook(newNotebookName.trim());
      setNewNotebookName("");
      setIsCreatingNotebook(false);
      await loadNotebooks();
      handleSelectNotebook(newNb.id);
    } catch (err) {
      console.error("Failed to create notebook", err);
    }
  };

  const handleDeleteNotebook = async (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    if (id === "c0000000-0000-0000-0000-000000000000" || id === "nb-1") {
      alert("The default notebook cannot be deleted.");
      return;
    }
    if (!confirm("Are you sure you want to delete this notebook and all of its documents? This action cannot be undone.")) {
      return;
    }
    try {
      await deleteNotebook(id);
      await loadNotebooks();
      if (activeNotebookId === id) {
        const remaining = notebooks.filter((nb) => nb.id !== id);
        if (remaining.length > 0) {
          handleSelectNotebook(remaining[0].id);
        } else {
          const defaultId = "c0000000-0000-0000-0000-000000000000";
          handleSelectNotebook(defaultId);
        }
      }
    } catch (err) {
      console.error("Failed to delete notebook", err);
    }
  };

  const links = [
    { name: "Dashboard", href: "/dashboard", icon: LayoutDashboard },
    { name: "Workspace", href: "/workspace", icon: FileEdit },
    { name: "Documents", href: "/documents", icon: Files },
    { name: "AI Chat", href: "/ai-chat", icon: Sparkles },
    { name: "Podcast Studio", href: "/podcast", icon: Mic },
    { name: "Knowledge Graph", href: "/graph", icon: Network },
  ];

  return (
    <aside className="w-[280px] h-screen fixed left-0 top-0 border-r border-white/10 bg-surface/40 backdrop-blur-[20px] flex flex-col p-6 z-50">
      <div className="mb-6 px-2">
        <Link href="/">
          <h1 className="font-display text-2xl font-bold bg-gradient-to-r from-primary to-secondary bg-clip-text text-transparent mb-1">
            OpenNotebook
          </h1>
        </Link>
        <p className="font-mono text-xs text-muted-foreground uppercase tracking-widest opacity-70">
          Research Engine
        </p>
      </div>

      <AnimatedButton 
        variant="primary" 
        className="w-full mb-6 shrink-0" 
        size="md"
        onClick={() => setIsCreatingNotebook(true)}
      >
        <Plus className="w-5 h-5" />
        New Notebook
      </AnimatedButton>

      <nav className="flex-1 space-y-5 overflow-y-auto no-scrollbar pr-1">
        {/* Navigation links */}
        <div className="space-y-1">
          {links.map((link) => {
            const isActive = pathname === link.href;
            const Icon = link.icon;
            return (
              <Link
                key={link.name}
                href={link.href}
                className={cn(
                  "flex items-center gap-3 px-3.5 py-2.5 rounded-xl transition-all duration-300 group",
                  isActive
                    ? "bg-white/10 border-l-2 border-primary text-primary font-medium shadow-[inset_0_1px_0_0_rgba(255,255,255,0.1)]"
                    : "text-muted-foreground hover:text-foreground hover:bg-white/5"
                )}
              >
                <Icon
                  className={cn(
                    "w-4.5 h-4.5 transition-transform duration-300",
                    isActive ? "scale-110 drop-shadow-[0_0_8px_rgba(192,193,255,0.5)]" : "group-hover:scale-110"
                  )}
                />
                <span className="font-body text-sm">{link.name}</span>
              </Link>
            );
          })}
        </div>

        {/* Notebooks Folder Tree Section */}
        <div className="border-t border-white/10 pt-4">
          <div className="flex items-center justify-between px-2 mb-2">
            <span className="font-mono text-[10px] text-muted-foreground uppercase tracking-widest opacity-70">
              Notebooks
            </span>
            <button
              onClick={() => setIsCreatingNotebook((prev) => !prev)}
              className="p-1 hover:bg-white/10 rounded-md text-muted-foreground hover:text-foreground transition-all"
              title="Create new notebook"
            >
              <Plus className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Inline Create Input */}
          {isCreatingNotebook && (
            <div className="px-2 mb-3">
              <input
                type="text"
                autoFocus
                placeholder="Notebook name..."
                value={newNotebookName}
                onChange={(e) => setNewNotebookName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    handleCreateNotebook();
                  } else if (e.key === "Escape") {
                    setIsCreatingNotebook(false);
                    setNewNotebookName("");
                  }
                }}
                className="bg-white/5 border border-white/10 rounded-lg px-2.5 py-1.5 text-xs text-foreground focus:outline-none focus:border-primary w-full placeholder:text-muted-foreground/40"
              />
            </div>
          )}

          {/* Folder Tree */}
          <div className="space-y-1">
            {notebooks.map((nb) => {
              const isSelected = activeNotebookId === nb.id;

              return (
                <div key={nb.id} className="space-y-0.5">
                  <div
                    onClick={() => handleSelectNotebook(nb.id)}
                    className={cn(
                      "group flex items-center justify-between px-2 py-1.5 rounded-lg transition-all cursor-pointer relative",
                      isSelected
                        ? "bg-white/10 text-primary font-medium shadow-[inset_0_1px_0_0_rgba(255,255,255,0.05)]"
                        : "text-muted-foreground hover:text-foreground hover:bg-white/5"
                    )}
                  >
                    <div className="flex items-center gap-2 overflow-hidden flex-1">
                      <Folder className="w-3.5 h-3.5 text-primary shrink-0" />
                      <span className="text-xs truncate" title={nb.name}>
                        {nb.name}
                      </span>
                    </div>

                    {nb.id !== "c0000000-0000-0000-0000-000000000000" && nb.id !== "nb-1" && (
                      <button
                        onClick={(e) => handleDeleteNotebook(e, nb.id)}
                        className="opacity-50 hover:opacity-100 p-1 hover:bg-rose-500/20 hover:text-rose-400 rounded transition-all text-muted-foreground ml-2 shrink-0"
                        title="Delete notebook"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </nav>

      <div className="mt-auto pt-4 border-t border-white/10 space-y-1.5 shrink-0">
        <Link
          href="/settings"
          className="flex items-center gap-3 px-3.5 py-2 text-muted-foreground hover:text-foreground transition-colors rounded-xl hover:bg-white/5"
        >
          <Settings className="w-4.5 h-4.5" />
          <span className="font-body text-sm">Settings</span>
        </Link>
        <Link
          href="/admin"
          className="flex items-center gap-3 px-3.5 py-2 text-muted-foreground hover:text-foreground transition-colors rounded-xl hover:bg-white/5"
        >
          <Shield className="w-4.5 h-4.5" />
          <span className="font-body text-sm">Admin</span>
        </Link>
        <Link
          href="/login"
          className="flex items-center gap-3 px-3.5 py-2 text-muted-foreground hover:text-red-400 transition-colors rounded-xl hover:bg-red-500/10"
        >
          <LogOut className="w-4.5 h-4.5" />
          <span className="font-body text-sm">Logout</span>
        </Link>
      </div>
    </aside>
  );
}
