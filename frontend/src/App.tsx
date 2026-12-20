import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Download,
  FileCheck2,
  History,
  Plus,
  ShieldCheck,
  ShieldAlert,
  Sparkles,
  Upload,
} from "lucide-react";
import { api } from "./api";
import { ArtworkCanvas } from "./components/ArtworkCanvas";
import { UploadModal } from "./components/UploadModal";
import { VersionCompareAndAudit } from "./components/VersionCompareAndAudit";
import { formatDuration, WorkflowStepper } from "./components/WorkflowStepper";
import type {
  ArtworkFamilySummary,
  AuditIntegrity,
  FamilyHistory,
  Product,
  User,
} from "./types";

export default function App() {
  const [users, setUsers] = useState<User[]>([]);
  const [currentUserId, setCurrentUserId] = useState<string>("u_designer");
  const [products, setProducts] = useState<Product[]>([]);
  const [families, setFamilies] = useState<ArtworkFamilySummary[]>([]);
  const [selectedFamilyId, setSelectedFamilyId] = useState<string | null>(null);
  const [history, setHistory] = useState<FamilyHistory | null>(null);
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>(null);
  const [selectedFindingId, setSelectedFindingId] = useState<number | null>(null);
  const [activeTab, setActiveTab] = useState<"inspect" | "workflow" | "history">("inspect");
  const [auditIntegrity, setAuditIntegrity] = useState<AuditIntegrity>({
    valid: true,
    total_events: 0,
    broken_seq_no: null,
    reason: "Loading...",
  });
  const [uploadMode, setUploadMode] = useState<"new" | "version" | null>(null);
  const [demoLoading, setDemoLoading] = useState(false);

  const loadBootstrap = useCallback(async () => {
    const [u, p, f, a] = await Promise.all([
      api.getUsers(),
      api.getProducts(),
      api.getArtworks(),
      api.verifyAudit(),
    ]);
    setUsers(u);
    setProducts(p);
    setFamilies(f);
    setAuditIntegrity(a);
    setSelectedFamilyId((prev) => prev ?? (f[0]?.id ?? null));
  }, []);

  const loadFamily = useCallback(async (famId: string, preferVersionId?: string) => {
    const h = await api.getFamilyHistory(famId);
    setHistory(h);
    setAuditIntegrity(h.audit_integrity);
    setSelectedVersionId((prev) => {
      if (preferVersionId && h.versions.some((v) => v.id === preferVersionId)) {
        return preferVersionId;
      }
      if (prev && h.versions.some((v) => v.id === prev)) {
        return prev;
      }
      return h.versions[0]?.id ?? null;
    });
  }, []);

  useEffect(() => {
    void loadBootstrap();
  }, [loadBootstrap]);

  useEffect(() => {
    if (selectedFamilyId) {
      void loadFamily(selectedFamilyId);
    } else {
      setHistory(null);
      setSelectedVersionId(null);
    }
  }, [selectedFamilyId, loadFamily]);

  const currentUser = users.find((u) => u.id === currentUserId) ?? {
    id: "u_designer",
    name: "Aarav (Designer)",
    role: "DESIGNER",
  };

  const activeVersion =
    history?.versions.find((v) => v.id === selectedVersionId) ?? history?.versions[0] ?? null;

  const handleUpload = async (params: {
    file: File;
    title?: string;
    productCode?: string;
    familyId?: string;
  }) => {
    const created = await api.uploadArtwork({
      file: params.file,
      uploadedBy: currentUser.id,
      familyId: params.familyId,
      title: params.title,
      productCode: params.productCode,
    });
    const list = await api.getArtworks();
    setFamilies(list);
    setSelectedFamilyId(created.family_id);
    await loadFamily(created.family_id, created.id);
    setActiveTab("inspect");
  };

  const handleLoadDemo = async () => {
    setDemoLoading(true);
    try {
      const h = await api.loadSampleDemo();
      const list = await api.getArtworks();
      setFamilies(list);
      setSelectedFamilyId(h.family.id);
      setHistory(h);
      setSelectedVersionId(h.versions[0]?.id ?? null);
      setAuditIntegrity(h.audit_integrity);
    } finally {
      setDemoLoading(false);
    }
  };

  const refreshAfterAction = async (familyId: string, versionId: string) => {
    const list = await api.getArtworks();
    setFamilies(list);
    await loadFamily(familyId, versionId);
  };

  return (
    <div className="min-h-screen flex flex-col bg-slate-50">
      {/* Top Navbar */}
      <header className="bg-white border-b border-slate-200 px-5 py-3 flex flex-wrap items-center justify-between gap-4 sticky top-0 z-30">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center shadow-xs">
            <FileCheck2 className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-base font-bold text-slate-900 leading-tight">
              PackGuard · Artwork Checker &amp; Version Tracker
            </h1>
            <p className="text-xs text-slate-500">
              Automated compliance checks + tamper-evident 5-stage sign-off
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Audit Chain Status Pill */}
          <button
            type="button"
            onClick={async () => setAuditIntegrity(await api.verifyAudit())}
            title={auditIntegrity.reason}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-semibold border transition ${
              auditIntegrity.valid
                ? "bg-emerald-50 text-emerald-800 border-emerald-200 hover:bg-emerald-100"
                : "bg-rose-50 text-rose-800 border-rose-200 hover:bg-rose-100"
            }`}
          >
            {auditIntegrity.valid ? (
              <ShieldCheck className="w-3.5 h-3.5" />
            ) : (
              <ShieldAlert className="w-3.5 h-3.5" />
            )}
            {auditIntegrity.valid
              ? `Audit Verified (${auditIntegrity.total_events})`
              : `Tamper Detected (#${auditIntegrity.broken_seq_no})`}
          </button>

          {/* Role Switcher */}
          <div className="flex items-center gap-2 bg-slate-100 px-3 py-1.5 rounded-lg border border-slate-200">
            <span className="text-xs font-medium text-slate-600">Acting as:</span>
            <select
              value={currentUserId}
              onChange={(e) => setCurrentUserId(e.target.value)}
              className="text-xs font-semibold text-slate-900 bg-transparent focus:outline-none"
            >
              {users.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name}
                </option>
              ))}
            </select>
          </div>

          <button
            type="button"
            onClick={() => setUploadMode("new")}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-700 shadow-xs transition"
          >
            <Plus className="w-4 h-4" />
            Upload Artwork
          </button>
        </div>
      </header>

      {/* Main Two-Column Layout */}
      <div className="flex-1 max-w-[1600px] w-full mx-auto px-4 py-5 grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left Queue Sidebar */}
        <aside className="lg:col-span-3 space-y-3">
          <div className="flex items-center justify-between px-1">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-500">
              Artworks ({families.length})
            </h2>
            <button
              type="button"
              disabled={demoLoading}
              onClick={handleLoadDemo}
              className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-800"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {demoLoading ? "Loading..." : "Load A02 Demo"}
            </button>
          </div>

          {families.length === 0 ? (
            <div className="bg-white rounded-xl border border-dashed border-slate-300 p-5 text-center space-y-3">
              <p className="text-xs text-slate-600">
                No artworks uploaded yet. Upload a new pack artwork or load the A02 v1 → v2 demo.
              </p>
              <div className="flex flex-col gap-2">
                <button
                  type="button"
                  onClick={() => setUploadMode("new")}
                  className="w-full py-2 px-3 rounded-lg bg-indigo-600 text-white text-xs font-semibold hover:bg-indigo-700"
                >
                  Upload Artwork
                </button>
                <button
                  type="button"
                  disabled={demoLoading}
                  onClick={handleLoadDemo}
                  className="w-full py-2 px-3 rounded-lg border border-slate-300 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50"
                >
                  {demoLoading ? "Loading Sample..." : "Load A02 v1 → v2 Demo"}
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2">
              {families.map((fam) => {
                const isSelected = fam.id === selectedFamilyId;
                return (
                  <button
                    key={fam.id}
                    type="button"
                    onClick={() => setSelectedFamilyId(fam.id)}
                    className={`w-full text-left p-3.5 rounded-xl border transition ${
                      isSelected
                        ? "bg-white border-indigo-500 ring-2 ring-indigo-500/20 shadow-sm"
                        : "bg-white border-slate-200 hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="font-semibold text-sm text-slate-900 line-clamp-1">
                        {fam.title}
                      </div>
                      <span className="text-[11px] font-mono text-slate-500 shrink-0">
                        v{fam.latest_version_number}
                      </span>
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      {fam.final_version_number && (
                        <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                          Final: v{fam.final_version_number}
                        </span>
                      )}
                      {fam.latest_status === "IN_REVIEW" && (
                        <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-amber-100 text-amber-800">
                          In Review
                        </span>
                      )}
                      {fam.latest_status === "CHANGES_REQUESTED" && (
                        <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-rose-100 text-rose-800">
                          Changes Requested
                        </span>
                      )}
                    </div>

                    {fam.waiting_on && (
                      <div className="mt-2 text-[11px] text-slate-600 flex items-center gap-1">
                        <Clock className="w-3 h-3 text-slate-400" />
                        Waiting on <strong>{fam.waiting_on}</strong> ·{" "}
                        {formatDuration(fam.waiting_seconds)}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </aside>

        {/* Main Workspace */}
        <main className="lg:col-span-9 space-y-4">
          {!history || !activeVersion ? (
            <div className="bg-white rounded-xl border border-slate-200 p-12 text-center text-sm text-slate-500">
              Select or upload an artwork on the left to inspect findings, approvals, and version history.
            </div>
          ) : (
            <>
              {/* Family Header + Version Strip */}
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-lg font-bold text-slate-900">{history.family.title}</h2>
                      {activeVersion.matched_product_code && (
                        <span className="text-xs font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-700 border border-slate-200">
                          SKU: {activeVersion.matched_product_code}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {history.family.final_version_number
                        ? `Final approved version: v${history.family.final_version_number} (Ready to Print)`
                        : "No version marked Ready to Print yet — human approvals required"}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <a
                      href={`/api/versions/${activeVersion.id}/export.csv`}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                    >
                      <Download className="w-3.5 h-3.5" />
                      Export CSV
                    </a>
                    <a
                      href={`/api/versions/${activeVersion.id}/export.json`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-300 bg-white text-slate-700 hover:bg-slate-50"
                    >
                      <Download className="w-3.5 h-3.5" />
                      Export JSON
                    </a>
                    <button
                      type="button"
                      onClick={() => setUploadMode("version")}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-900 text-white hover:bg-slate-800"
                    >
                      <Upload className="w-3.5 h-3.5" />
                      Upload v{history.family.latest_version_number + 1}
                    </button>
                  </div>
                </div>

                {/* Version Selector Pills + Navigation Tabs */}
                <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {history.versions.map((ver) => {
                      const active = ver.id === activeVersion.id;
                      return (
                        <button
                          key={ver.id}
                          type="button"
                          onClick={() => {
                            setSelectedVersionId(ver.id);
                            setSelectedFindingId(null);
                          }}
                          className={`px-3 py-1 rounded-lg text-xs font-semibold border transition ${
                            active
                              ? "bg-indigo-600 text-white border-indigo-600"
                              : "bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100"
                          }`}
                        >
                          v{ver.version_number} · {ver.status.replace(/_/g, " ")}
                        </button>
                      );
                    })}
                  </div>

                  <div className="flex items-center bg-slate-100 p-1 rounded-lg">
                    {(
                      [
                        ["inspect", "1. Automated Check"],
                        ["workflow", "2. Approvals & Sign-off"],
                        ["history", "3. Version Diff & Audit"],
                      ] as const
                    ).map(([key, label]) => (
                      <button
                        key={key}
                        type="button"
                        onClick={() => setActiveTab(key)}
                        className={`px-3 py-1 rounded-md text-xs font-semibold transition ${
                          activeTab === key
                            ? "bg-white text-slate-900 shadow-xs"
                            : "text-slate-600 hover:text-slate-900"
                        }`}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              {/* Tab 1: Automated Check Canvas + Rule-Cited Findings */}
              {activeTab === "inspect" && (
                <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
                  <div className="xl:col-span-7">
                    <ArtworkCanvas
                      imageUrl={activeVersion.image_url}
                      alt={activeVersion.artwork_label}
                      findings={activeVersion.findings}
                      selectedFindingId={selectedFindingId}
                      onSelectFinding={setSelectedFindingId}
                    />
                  </div>

                  <div className="xl:col-span-5 space-y-3">
                    <div
                      className={`rounded-xl border p-4 ${
                        activeVersion.auto_check_clean
                          ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                          : "bg-rose-50 border-rose-200 text-rose-900"
                      }`}
                    >
                      <div className="flex items-center gap-2 font-semibold text-sm">
                        {activeVersion.auto_check_clean ? (
                          <CheckCircle2 className="w-5 h-5 text-emerald-600" />
                        ) : (
                          <AlertCircle className="w-5 h-5 text-rose-600" />
                        )}
                        {activeVersion.auto_check_clean
                          ? "Automated Compliance Checks Passed"
                          : `${activeVersion.findings.length} Compliance Issue(s) Found`}
                      </div>
                      <p className="text-xs mt-1 opacity-90">
                        {activeVersion.auto_check_clean
                          ? "All automated rules passed. Human sign-off across all 5 steps is still required before Ready to Print."
                          : "Click a finding below to highlight its exact location on the pack artwork."}
                      </p>
                    </div>

                    <div className="space-y-2.5">
                      {activeVersion.findings.map((f, idx) => {
                        const isClean = f.error_type === "NONE";
                        const isSelected = selectedFindingId === f.id;
                        return (
                          <button
                            key={f.id}
                            type="button"
                            onClick={() =>
                              setSelectedFindingId(isSelected ? null : f.id)
                            }
                            className={`w-full text-left bg-white rounded-xl border p-3.5 shadow-xs transition ${
                              isSelected
                                ? "border-rose-500 ring-2 ring-rose-500/20"
                                : "border-slate-200 hover:border-slate-300"
                            }`}
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-1.5">
                                {!isClean && (
                                  <span className="w-5 h-5 rounded-full bg-rose-600 text-white text-[11px] font-bold inline-flex items-center justify-center">
                                    {idx + 1}
                                  </span>
                                )}
                                <span
                                  className={`text-xs font-bold ${
                                    isClean ? "text-emerald-700" : "text-rose-700"
                                  }`}
                                >
                                  {f.error_type}
                                </span>
                              </div>
                              <div className="flex items-center gap-1.5">
                                <span className="text-[11px] font-semibold px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200">
                                  Rule {f.rule_id}
                                </span>
                                {f.panel && (
                                  <span className="text-[11px] font-medium px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                                    {f.panel}
                                  </span>
                                )}
                                <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">
                                  {f.source}
                                </span>
                              </div>
                            </div>
                            <p className="mt-2 text-xs text-slate-700 leading-relaxed">
                              {f.detail}
                            </p>
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </div>
              )}

              {/* Tab 2: 5-Step Approvals & Permissions */}
              {activeTab === "workflow" && (
                <WorkflowStepper
                  version={activeVersion}
                  currentUser={currentUser}
                  onApprove={async (c) => {
                    await api.approveVersion(activeVersion.id, currentUser.id, c);
                    await refreshAfterAction(history.family.id, activeVersion.id);
                  }}
                  onReject={async (c) => {
                    await api.rejectVersion(activeVersion.id, currentUser.id, c);
                    await refreshAfterAction(history.family.id, activeVersion.id);
                  }}
                />
              )}

              {/* Tab 3: Side-by-Side Compare & Tamper-Evident Audit Log */}
              {activeTab === "history" && (
                <VersionCompareAndAudit
                  versions={history.versions}
                  auditEvents={history.audit_events}
                  auditIntegrity={history.audit_integrity}
                  onVerifyAudit={async () => {
                    const res = await api.verifyAudit();
                    setAuditIntegrity(res);
                    await loadFamily(history.family.id, activeVersion.id);
                  }}
                />
              )}
            </>
          )}
        </main>
      </div>

      {/* Upload Modal */}
      <UploadModal
        open={uploadMode !== null}
        onClose={() => setUploadMode(null)}
        currentUser={currentUser}
        products={products}
        targetFamily={
          uploadMode === "version" && history
            ? {
                id: history.family.id,
                title: history.family.title,
                nextVersion: history.family.latest_version_number + 1,
                productCode: history.family.product_code,
              }
            : null
        }
        onSubmit={handleUpload}
      />
    </div>
  );
}
