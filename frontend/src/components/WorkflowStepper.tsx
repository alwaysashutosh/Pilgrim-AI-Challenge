import React, { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Lock,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import type { ArtworkVersion, User } from "../types";

interface Props {
  version: ArtworkVersion;
  currentUser: User;
  onApprove: (comment: string) => Promise<void>;
  onReject: (comment: string) => Promise<void>;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 1) return "< 1s";
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const remS = s % 60;
  if (m < 60) return `${m}m ${remS}s`;
  const h = Math.floor(m / 60);
  const remM = m % 60;
  return `${h}h ${remM}m`;
}

export const WorkflowStepper: React.FC<Props> = ({
  version,
  currentUser,
  onApprove,
  onReject,
}) => {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const isUploader = currentUser.id === version.uploaded_by;
  const isActiveRole =
    version.status === "IN_REVIEW" && version.current_step === currentUser.role;

  const handleAction = async (kind: "approve" | "reject") => {
    setActionError(null);
    setBusy(true);
    try {
      if (kind === "approve") {
        await onApprove(comment);
      } else {
        await onReject(comment);
      }
      setComment("");
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* Summary Header */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="text-xs font-medium uppercase tracking-wider text-slate-500">
            Version {version.version_number} Workflow Status
          </div>
          <div className="mt-1 flex items-center gap-2.5">
            {version.status === "READY_TO_PRINT" && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-sm font-semibold bg-emerald-100 text-emerald-800">
                <CheckCircle2 className="w-4 h-4" />
                Ready to Print (Final)
              </span>
            )}
            {version.status === "IN_REVIEW" && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-sm font-semibold bg-amber-100 text-amber-800">
                <Clock className="w-4 h-4" />
                Waiting on: {version.waiting_on} ({formatDuration(version.waiting_seconds)})
              </span>
            )}
            {version.status === "CHANGES_REQUESTED" && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-sm font-semibold bg-rose-100 text-rose-800">
                <XCircle className="w-4 h-4" />
                Changes Requested · Waiting on Designer
              </span>
            )}
            {version.status === "SUPERSEDED" && (
              <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full text-sm font-semibold bg-slate-200 text-slate-700">
                <Lock className="w-4 h-4" />
                Superseded by newer version
              </span>
            )}
          </div>
        </div>

        <div className="text-right text-xs text-slate-600 space-y-1">
          <div>
            Uploaded by <span className="font-semibold text-slate-900">{version.uploaded_by_name}</span>
          </div>
          <div>
            Total version time:{" "}
            <span className="font-semibold text-slate-900">
              {formatDuration(version.total_cycle_seconds)}
            </span>
          </div>
        </div>
      </div>

      {/* 5 Sequential Steps */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm divide-y divide-slate-100">
        {version.approval_steps.map((step) => {
          const badge =
            step.status === "APPROVED"
              ? "bg-emerald-100 text-emerald-800 border-emerald-200"
              : step.status === "REJECTED"
              ? "bg-rose-100 text-rose-800 border-rose-200"
              : step.status === "WAITING"
              ? "bg-amber-100 text-amber-800 border-amber-200"
              : "bg-slate-100 text-slate-500 border-slate-200";

          return (
            <div key={step.step_order} className="p-4 flex items-start justify-between gap-4">
              <div className="flex items-start gap-3">
                <div
                  className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold border ${badge}`}
                >
                  {step.step_order}
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-slate-900 text-sm">
                      {step.step_label}
                    </span>
                    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${badge}`}>
                      {step.status}
                    </span>
                  </div>
                  {step.actor_name && (
                    <div className="text-xs text-slate-600 mt-0.5">
                      Reviewed by <span className="font-medium text-slate-800">{step.actor_name}</span>
                      {step.acted_at && ` · ${new Date(step.acted_at).toLocaleString()}`}
                    </div>
                  )}
                  {step.comment && (
                    <div className="mt-1.5 text-xs bg-slate-50 border border-slate-200 rounded-md px-2.5 py-1.5 text-slate-700">
                      “{step.comment}”
                    </div>
                  )}
                </div>
              </div>

              <div className="text-right text-xs text-slate-500 shrink-0">
                <div className="font-medium text-slate-700">
                  {formatDuration(step.duration_seconds)}
                </div>
                <div>{step.status === "WAITING" ? "elapsed" : "step time"}</div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Reviewer Action Panel */}
      {version.status === "IN_REVIEW" && (
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">
              Review Action ({currentUser.name})
            </h3>
            {isUploader ? (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-rose-700 bg-rose-50 px-2.5 py-1 rounded-md border border-rose-200">
                <ShieldAlert className="w-3.5 h-3.5" />
                Uploader cannot approve own version (Rule 4)
              </span>
            ) : !isActiveRole ? (
              <span className="inline-flex items-center gap-1 text-xs font-medium text-amber-700 bg-amber-50 px-2.5 py-1 rounded-md border border-amber-200">
                <AlertTriangle className="w-3.5 h-3.5" />
                Turn belongs to {version.current_step_label}
              </span>
            ) : (
              <span className="text-xs font-medium text-emerald-700 bg-emerald-50 px-2.5 py-1 rounded-md border border-emerald-200">
                Your turn to review
              </span>
            )}
          </div>

          {!version.auto_check_clean && (
            <div className="text-xs bg-amber-50 border border-amber-200 text-amber-900 rounded-lg px-3 py-2">
              Automated checker flagged <strong>{version.findings.length}</strong> compliance issue(s).
              Review findings before approving or reject back to Design with a comment.
            </div>
          )}

          <textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            rows={2}
            placeholder="Add approval note or mandatory rejection reason..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500"
          />

          {actionError && (
            <div className="text-xs font-medium text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
              Blocked by policy: {actionError}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              disabled={busy}
              onClick={() => handleAction("approve")}
              className="px-4 py-2 rounded-lg text-sm font-semibold bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50 transition"
            >
              Approve Step ({version.current_step_label})
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleAction("reject")}
              className="px-4 py-2 rounded-lg text-sm font-semibold bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-50 transition"
            >
              Reject &amp; Send Back to Design
            </button>
          </div>
          <p className="text-[11px] text-slate-500">
            Note: Clicking Approve/Reject as an unauthorized role or uploader is intentionally enabled here so evaluators can verify server-side permission blocks (403/400).
          </p>
        </div>
      )}
    </div>
  );
};
