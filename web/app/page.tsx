"use client";

import React, { useState } from "react";
import { Play, Sparkles, Video, CheckCircle2, AlertTriangle, ShieldCheck, RefreshCw } from "lucide-react";

export default function Dashboard() {
  const [videoUrl, setVideoUrl] = useState("");
  const [campaign, setCampaign] = useState("ymh_2b1c_december");
  const [loading, setLoading] = useState(false);
  const [statusMsg, setStatusMsg] = useState<{ text: string; type: "success" | "error" } | null>(null);

  const handleDispatch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!videoUrl) return;

    setLoading(true);
    setStatusMsg(null);

    try {
      const res = await fetch("/api/dispatch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          video_url: videoUrl,
          campaign_id: campaign,
          mode: "clip",
        }),
      });

      const data = await res.json();
      if (res.ok) {
        setStatusMsg({ text: "Pipeline triggered successfully! Check Telegram and Windows Runner.", type: "success" });
        setVideoUrl("");
      } else {
        setStatusMsg({ text: "Trigger failed: " + (data.error || "Unknown error"), type: "error" });
      }
    } catch (err: any) {
      setStatusMsg({ text: "Network error: " + err.message, type: "error" });
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 p-6 md:p-12 font-sans">
      <div className="max-w-6xl mx-auto space-y-8">
        
        {/* Header */}
        <header className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4 border-b border-slate-800 pb-6">
          <div>
            <h1 className="text-3xl font-bold tracking-tight text-white flex items-center gap-3">
              <Sparkles className="w-8 h-8 text-emerald-400" /> Whop Clipper Studio
            </h1>
            <p className="text-sm text-slate-400 mt-1">
              Autonomous $0-Compute Pipeline | Smart Campaign Router
            </p>
          </div>
          <div className="flex items-center gap-3 bg-slate-900 border border-slate-800 px-4 py-2 rounded-xl text-sm">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-pulse"></span>
            <span className="text-slate-300 font-medium">Runner: toshiba-whop-runner (Listening)</span>
          </div>
        </header>

        {/* Dispatcher Box */}
        <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6 md:p-8 shadow-xl">
          <h2 className="text-xl font-semibold text-white mb-2 flex items-center gap-2">
            <Play className="w-5 h-5 text-emerald-400" /> Start Autonomous Clipping
          </h2>
          <p className="text-sm text-slate-400 mb-6">
            Enter YouTube Episode URL to scout viral moments (Gemini AI), auto-render 9:16 vertical clips with subtitles on your local runner, and deliver to Telegram.
          </p>

          <form onSubmit={handleDispatch} className="space-y-4">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="md:col-span-2">
                <label className="block text-xs font-medium text-slate-400 mb-1">YouTube Episode URL</label>
                <input
                  type="url"
                  required
                  placeholder="https://www.youtube.com/watch?v=..."
                  value={videoUrl}
                  onChange={(e) => setVideoUrl(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl px-4 py-3 text-white placeholder-slate-600 focus:outline-none focus:border-emerald-500 transition"
                />
              </div>

              <div>
                <label className="block text-xs font-medium text-slate-400 mb-1">Target Campaign</label>
                <select
                  value={campaign}
                  onChange={(e) => setCampaign(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-800 rounded-xl px-4 py-3 text-white focus:outline-none focus:border-emerald-500 transition"
                >
                  <option value="ymh_2b1c_december">December 2B1C ($1.00/1K - YouTube)</option>
                  <option value="samsung_galaxy">Samsung Foldable ($2.00/1K - Instagram)</option>
                  <option value="nba_france">NBA France ($1.00/1K - French)</option>
                </select>
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full md:w-auto px-8 py-3.5 bg-emerald-500 hover:bg-emerald-400 disabled:bg-slate-800 text-slate-950 font-semibold rounded-xl transition flex items-center justify-center gap-2 shadow-lg shadow-emerald-500/10 cursor-pointer"
            >
              {loading ? (
                <>
                  <RefreshCw className="w-5 h-5 animate-spin" /> Launching Workflow...
                </>
              ) : (
                <>
                  <Play className="w-5 h-5 fill-current" /> Start Clipping Pipeline
                </>
              )}
            </button>
          </form>

          {statusMsg && (
            <div className={`mt-4 p-4 rounded-xl text-sm flex items-center gap-3 ${statusMsg.type === "success" ? "bg-emerald-950/60 border border-emerald-800 text-emerald-300" : "bg-rose-950/60 border border-rose-800 text-rose-300"}`}>
              {statusMsg.type === "success" ? <CheckCircle2 className="w-5 h-5" /> : <AlertTriangle className="w-5 h-5" />}
              <span>{statusMsg.text}</span>
            </div>
          )}
        </div>

        {/* Grid: Campaigns & Channels */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          
          {/* Active Campaigns Radar */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6">
            <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
              <ShieldCheck className="w-5 h-5 text-emerald-400" /> Active Verified Campaigns
            </h3>
            <div className="space-y-3">
              <div className="p-3.5 bg-slate-950 border border-slate-800/80 rounded-xl flex justify-between items-center">
                <div>
                  <div className="font-medium text-white text-sm">December 2B1C Clipping</div>
                  <div className="text-xs text-slate-400">YMH Studios | Cap: $150 | Pool: $2,749</div>
                </div>
                <span className="text-xs font-semibold px-2.5 py-1 bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 rounded-lg">$1.00/1K</span>
              </div>

              <div className="p-3.5 bg-slate-950 border border-slate-800/80 rounded-xl flex justify-between items-center">
                <div>
                  <div className="font-medium text-white text-sm">Samsung Galaxy Foldable</div>
                  <div className="text-xs text-slate-400">Instagram (@khaledusa504) | Pool: $11,160</div>
                </div>
                <span className="text-xs font-semibold px-2.5 py-1 bg-blue-500/10 border border-blue-500/20 text-blue-400 rounded-lg">$2.00/1K</span>
              </div>

              <div className="p-3.5 bg-slate-950 border border-slate-800/80 rounded-xl flex justify-between items-center">
                <div>
                  <div className="font-medium text-white text-sm">NBA FRANCE</div>
                  <div className="text-xs text-slate-400">French Audio | Night Posting 00:30 CET</div>
                </div>
                <span className="text-xs font-semibold px-2.5 py-1 bg-purple-500/10 border border-purple-500/20 text-purple-400 rounded-lg">$1.00/1K</span>
              </div>
            </div>
          </div>

          {/* Connected Accounts Map */}
          <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6">
            <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
              <Video className="w-5 h-5 text-rose-400" /> Dedicated Channel Routes
            </h3>
            <div className="space-y-3">
              <div className="p-3.5 bg-slate-950 border border-slate-800/80 rounded-xl flex items-center justify-between">
                <div>
                  <div className="text-sm font-medium text-white">YouTube Shorts</div>
                  <div className="text-xs text-slate-400">@khaledusa-j2t (English Global Comedy)</div>
                </div>
                <span className="text-xs px-2 py-0.5 bg-emerald-500/10 text-emerald-400 rounded font-medium">ACTIVE</span>
              </div>

              <div className="p-3.5 bg-slate-950 border border-slate-800/80 rounded-xl flex items-center justify-between">
                <div>
                  <div className="text-sm font-medium text-white">TikTok</div>
                  <div className="text-xs text-slate-400">@khaledusa8 (94% Algeria / MENA Traffic)</div>
                </div>
                <span className="text-xs px-2 py-0.5 bg-amber-500/10 text-amber-400 rounded font-medium">MENA ONLY</span>
              </div>

              <div className="p-3.5 bg-slate-950 border border-slate-800/80 rounded-xl flex items-center justify-between">
                <div>
                  <div className="text-sm font-medium text-white">Instagram Creator</div>
                  <div className="text-xs text-slate-400">@khaledusa504 (US Tech / Samsung)</div>
                </div>
                <span className="text-xs px-2 py-0.5 bg-blue-500/10 text-blue-400 rounded font-medium">READY</span>
              </div>
            </div>
          </div>

        </div>

      </div>
    </div>
  );
}
