"use client";

import React, { useState } from "react";
import {
  Play,
  Sparkles,
  Video,
  CheckCircle2,
  AlertTriangle,
  ShieldCheck,
  RefreshCw,
  Cloud,
  Laptop,
  Search,
  BarChart3,
  Wand2,
} from "lucide-react";

export default function Dashboard() {
  const [mode, setMode] = useState<"cloud" | "youtube">("cloud");
  const [videoUrl, setVideoUrl] = useState("");
  const [campaign, setCampaign] = useState("custom");
  const [maxClips, setMaxClips] = useState("2");
  const [customPrompt, setCustomPrompt] = useState("");
  const [auditHandle, setAuditHandle] = useState("@khaledusa-j2t");
  const [loadingAction, setLoadingAction] = useState<string | null>(null);
  const [statusMsg, setStatusMsg] = useState<{ text: string; type: "success" | "error" } | null>(null);

  const triggerAction = async (
    action: "cloud" | "youtube" | "scout" | "analytics" | "audit",
    payload: Record<string, string> = {}
  ) => {
    setLoadingAction(action);
    setStatusMsg(null);
    try {
      const res = await fetch("/api/dispatch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, ...payload }),
      });
      const data = await res.json();
      if (res.ok) {
        setStatusMsg({ text: data.message || "Triggered successfully!", type: "success" });
        if (action === "cloud" || action === "youtube") setVideoUrl("");
      } else {
        setStatusMsg({ text: "Error: " + (data.error || "Unknown"), type: "error" });
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      setStatusMsg({ text: "Network error: " + msg, type: "error" });
    } finally {
      setLoadingAction(null);
    }
  };

  const handleMainSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!videoUrl) return;
    triggerAction(mode, {
      video_url: videoUrl,
      campaign_id: campaign,
      max_clips: maxClips,
      custom_prompt: customPrompt,
    });
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 p-4 md:p-10 font-sans">
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Header */}
        <header className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4 border-b border-slate-800 pb-5">
          <div>
            <h1 className="text-2xl md:text-3xl font-bold tracking-tight text-white flex items-center gap-3">
              <Sparkles className="w-7 h-7 text-emerald-400" /> Whop Clipper Studio v2
            </h1>
            <p className="text-xs md:text-sm text-slate-400 mt-1">
              Phone-First Cloud Studio | Prompt-Driven Editing & SEO Feedback Loop ($0)
            </p>
          </div>
          <div className="flex items-center gap-2.5 bg-slate-900 border border-slate-800 px-3.5 py-2 rounded-xl text-xs">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-pulse"></span>
            <span className="text-slate-300 font-medium">Cloud: Unlimited | Runner: Hybrid YT</span>
          </div>
        </header>

        {/* Visual 5-Node Interactive Pipeline */}
        <section className="grid grid-cols-2 md:grid-cols-5 gap-3">
          <button
            type="button"
            onClick={() => triggerAction("scout")}
            disabled={loadingAction !== null}
            className="text-left p-4 rounded-2xl bg-slate-900 border border-amber-500/30 hover:border-amber-400 transition cursor-pointer"
          >
            <div className="flex items-center justify-between text-xs text-amber-400 font-semibold mb-1">
              <span>1. Scout V2</span>
              <Search className="w-4 h-4" />
            </div>
            <div className="text-sm font-medium text-white">Campaign + Rules</div>
            <div className="text-[11px] text-slate-400 mt-1">Tap to scan now</div>
          </button>

          <div className="p-4 rounded-2xl bg-slate-900 border border-purple-500/30">
            <div className="flex items-center justify-between text-xs text-purple-400 font-semibold mb-1">
              <span>2. AI Prompt</span>
              <Wand2 className="w-4 h-4" />
            </div>
            <div className="text-sm font-medium text-white">Custom Brief</div>
            <div className="text-[11px] text-slate-400 mt-1">Paste rules below</div>
          </div>

          <button
            type="button"
            onClick={() => setMode("cloud")}
            className={`text-left p-4 rounded-2xl border transition cursor-pointer ${
              mode === "cloud"
                ? "bg-emerald-950/40 border-emerald-400"
                : "bg-slate-900 border-slate-800 hover:border-slate-700"
            }`}
          >
            <div className="flex items-center justify-between text-xs text-emerald-400 font-semibold mb-1">
              <span>3. Cloud 100%</span>
              <Cloud className="w-4 h-4" />
            </div>
            <div className="text-sm font-medium text-white">No Laptop Needed</div>
            <div className="text-[11px] text-slate-400 mt-1">Drive / MP4 / Twitch</div>
          </button>

          <button
            type="button"
            onClick={() => setMode("youtube")}
            className={`text-left p-4 rounded-2xl border transition cursor-pointer ${
              mode === "youtube"
                ? "bg-blue-950/40 border-blue-400"
                : "bg-slate-900 border-slate-800 hover:border-slate-700"
            }`}
          >
            <div className="flex items-center justify-between text-xs text-blue-400 font-semibold mb-1">
              <span>4. YT Hybrid</span>
              <Laptop className="w-4 h-4" />
            </div>
            <div className="text-sm font-medium text-white">Home Runner</div>
            <div className="text-[11px] text-slate-400 mt-1">YouTube Podcasts</div>
          </button>

          <button
            type="button"
            onClick={() => triggerAction("analytics")}
            disabled={loadingAction !== null}
            className="col-span-2 md:col-span-1 text-left p-4 rounded-2xl bg-slate-900 border border-cyan-500/30 hover:border-cyan-400 transition cursor-pointer"
          >
            <div className="flex items-center justify-between text-xs text-cyan-400 font-semibold mb-1">
              <span>5. Analytics</span>
              <BarChart3 className="w-4 h-4" />
            </div>
            <div className="text-sm font-medium text-white">Views + Learning</div>
            <div className="text-[11px] text-slate-400 mt-1">Tap to analyze</div>
          </button>
        </section>

        {/* Main Studio Form */}
        <section className="bg-slate-900 border border-slate-800 rounded-2xl p-5 md:p-7 shadow-xl space-y-5">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-white flex items-center gap-2">
                {mode === "cloud" ? (
                  <>
                    <Cloud className="w-5 h-5 text-emerald-400" /> Cloud Studio (Phone Only - No Laptop)
                  </>
                ) : (
                  <>
                    <Laptop className="w-5 h-5 text-blue-400" /> YouTube Hybrid Pipeline (Needs Runner)
                  </>
                )}
              </h2>
              <p className="text-xs text-slate-400 mt-1">
                {mode === "cloud"
                  ? "Paste Direct MP4 / Frame.io / Google Drive / Twitch link + your campaign prompt."
                  : "Paste YouTube episode link + campaign prompt for your Toshiba runner."}
              </p>
            </div>
            <div className="flex bg-slate-950 p-1 rounded-xl border border-slate-800 text-xs">
              <button
                type="button"
                onClick={() => setMode("cloud")}
                className={`px-3 py-1.5 rounded-lg font-medium transition cursor-pointer ${
                  mode === "cloud" ? "bg-emerald-500 text-slate-950" : "text-slate-400"
                }`}
              >
                Cloud 100%
              </button>
              <button
                type="button"
                onClick={() => setMode("youtube")}
                className={`px-3 py-1.5 rounded-lg font-medium transition cursor-pointer ${
                  mode === "youtube" ? "bg-blue-500 text-slate-950" : "text-slate-400"
                }`}
              >
                YT Hybrid
              </button>
            </div>
          </div>

          <form onSubmit={handleMainSubmit} className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
              <div className="md:col-span-2">
                <label className="block text-xs font-medium text-slate-400 mb-1">Source Media URL</label>
                <input
                  type="url"
                  required
                  placeholder={mode === "cloud" ? "https://drive.google.com/... or .mp4" : "https://www.youtube.com/watch?v=..."}
                  value={videoUrl}
                  onChange={(e) => setVideoUrl(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl px-4 py-3 text-sm text-white placeholder-slate-600 focus:outline-none focus:border-emerald-500"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Campaign Template</label>
                <select
                  value={campaign}
                  onChange={(e) => setCampaign(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-3 text-sm text-white focus:outline-none focus:border-emerald-500"
                >
                  <option value="custom">Custom Prompt Campaign</option>
                  <option value="ymh_2b1c_december">2B1C / Comedy Podcast</option>
                  <option value="samsung_foldable">Samsung Z Fold8 ($2/1K)</option>
                  <option value="spyro_reveal">Spyro Reveal ($2/1K)</option>
                </select>
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Max Clips</label>
                <select
                  value={maxClips}
                  onChange={(e) => setMaxClips(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-3 text-sm text-white focus:outline-none focus:border-emerald-500"
                >
                  <option value="1">1 Clip</option>
                  <option value="2">2 Clips (Safe Daily Max)</option>
                  <option value="3">3 Clips</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-400 mb-1">
                Custom Campaign Prompt & Rules (AI will follow this strictly)
              </label>
              <textarea
                rows={3}
                placeholder="Example: Cut 15-24s vertical clips focusing on funny moments. No ad reads. Do not add #Ad unless required. Keep titles clean without @mentions."
                value={customPrompt}
                onChange={(e) => setCustomPrompt(e.target.value)}
                className="w-full bg-slate-950 border border-slate-800 rounded-xl px-4 py-3 text-sm text-white placeholder-slate-600 focus:outline-none focus:border-emerald-500"
              />
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <button
                type="submit"
                disabled={loadingAction !== null}
                className="px-7 py-3 bg-emerald-500 hover:bg-emerald-400 disabled:bg-slate-800 text-slate-950 font-semibold rounded-xl transition flex items-center gap-2 cursor-pointer text-sm"
              >
                {loadingAction === "cloud" || loadingAction === "youtube" ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin" /> Launching...
                  </>
                ) : (
                  <>
                    <Play className="w-4 h-4 fill-current" /> Run {mode === "cloud" ? "Cloud Studio" : "YouTube Hybrid"}
                  </>
                )}
              </button>
            </div>
          </form>

          {statusMsg && (
            <div
              className={`p-3.5 rounded-xl text-sm flex items-center gap-2.5 ${
                statusMsg.type === "success"
                  ? "bg-emerald-950/60 border border-emerald-800 text-emerald-300"
                  : "bg-rose-950/60 border border-rose-800 text-rose-300"
              }`}
            >
              {statusMsg.type === "success" ? <CheckCircle2 className="w-5 h-5" /> : <AlertTriangle className="w-5 h-5" />}
              <span>{statusMsg.text}</span>
            </div>
          )}
        </section>

        {/* Channel SEO Auditor & Dedicated Niche Map */}
        <section className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {/* SEO Auditor */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-4">
            <h3 className="text-base font-semibold text-white flex items-center gap-2">
              <ShieldCheck className="w-5 h-5 text-emerald-400" /> Channel SEO & Settings Auditor
            </h3>
            <p className="text-xs text-slate-400">
              Audit any YouTube channel tags, titles, niche purity & Instagram creator checklist directly to Telegram.
            </p>
            <div className="flex gap-2">
              <input
                type="text"
                value={auditHandle}
                onChange={(e) => setAuditHandle(e.target.value)}
                placeholder="@khaledusa-j2t"
                className="flex-1 bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-emerald-500"
              />
              <button
                type="button"
                disabled={loadingAction !== null}
                onClick={() => triggerAction("audit", { channel_handle: auditHandle })}
                className="px-4 py-2.5 bg-slate-800 hover:bg-slate-700 text-white text-sm font-medium rounded-xl transition cursor-pointer flex items-center gap-2"
              >
                {loadingAction === "audit" ? <RefreshCw className="w-4 h-4 animate-spin" /> : <ShieldCheck className="w-4 h-4 text-emerald-400" />}
                Audit Now
              </button>
            </div>
          </div>

          {/* Dedicated Niche Channels */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 space-y-3">
            <h3 className="text-base font-semibold text-white flex items-center gap-2">
              <Video className="w-5 h-5 text-rose-400" /> Niche-Separated Channels
            </h3>
            <div className="space-y-2 text-xs">
              <div className="p-3 bg-slate-950 border border-slate-800 rounded-xl flex justify-between items-center">
                <div>
                  <div className="font-medium text-white">YT #1: @khaledusa-j2t (Podcasts & Comedy)</div>
                  <div className="text-slate-400">8.2K views | 94% Tier 1-2 | Max 2/day | No #Ad</div>
                </div>
                <span className="px-2 py-0.5 bg-emerald-500/10 text-emerald-400 rounded font-medium">PROVEN</span>
              </div>
              <div className="p-3 bg-slate-950 border border-slate-800 rounded-xl flex justify-between items-center">
                <div>
                  <div className="font-medium text-white">YT #2: Dedicated Gaming Channel</div>
                  <div className="text-slate-400">Separate niche for Gaming campaigns only</div>
                </div>
                <span className="px-2 py-0.5 bg-blue-500/10 text-blue-400 rounded font-medium">PLANNED</span>
              </div>
              <div className="p-3 bg-slate-950 border border-slate-800 rounded-xl flex justify-between items-center">
                <div>
                  <div className="font-medium text-white">IG: @khaledusa504 | TikTok: @khaledusa8</div>
                  <div className="text-slate-400">IG: Tech/Creator | TT: MENA/French only</div>
                </div>
                <span className="px-2 py-0.5 bg-amber-500/10 text-amber-400 rounded font-medium">ROUTED</span>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
