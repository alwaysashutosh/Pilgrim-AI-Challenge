import React, { useState } from "react";
import { ArrowRight, CheckCircle2, ShieldCheck, ShieldAlert } from "lucide-react";
import type { ArtworkVersion, AuditEvent, AuditIntegrity } from "../types";
import { formatDuration } from "./WorkflowStepper";

interface Props {
  versions: ArtworkVersion[];
  auditEvents: AuditEvent[];
  auditIntegrity: AuditIntegrity;
  onVerifyAudit: () => Promise<void>;
}

export const VersionCompareAndAudit: React.FC<Props> = ({
  versions,
  auditEvents,
  auditIntegrity,
  onVerifyAudit,
}) => {
  const sortedAsc = [...versions].sort((a, b) => a.version_number - b.version_number);
  const [leftId, setLeftId] = useState<string>(sortedAsc[0]?.id ?? "");
  const [rightId, setRightId] = useState<string>(
    sortedAsc[sortedAsc.length - 1]?.id ?? ""
  );

  const leftVer = sortedAsc.find((v) => v.id === leftId) ?? sortedAsc[0];
  const rightVer =
    sortedAsc.find((v) => v.id === rightId) ?? sortedAsc[sortedAsc.length - 1];

  return (
    <div className="space-y-6">
      {/* Side-by-Side Version Comparison */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Side-by-Side Version Comparison
            </h3>
            <p className="text-xs text-slate-500">
              Compare artwork revisions and compliance findings across versions
            </p>
          </div>
          {sortedAsc.length >= 2 && (
            <div className="flex items-center gap-2 text-xs">
              <select
                value={leftVer?.id ?? ""}
                onChange={(e) => setLeftId(e.target.value)}
                className="rounded-md border border-slate-300 px-2.5 py-1.5 bg-white"
              >
                {sortedAsc.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version_number} ({v.status})
                  </option>
                ))}
              </select>
              <ArrowRight className="w-4 h-4 text-slate-400" />
              <select
                value={rightVer?.id ?? ""}
                onChange={(e) => setRightId(e.target.value)}
                className="rounded-md border border-slate-300 px-2.5 py-1.5 bg-white"
              >
                {sortedAsc.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version_number} ({v.status})
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>

        {sortedAsc.length < 2 ? (
          <div className="text-xs text-slate-500 bg-slate-50 rounded-lg p-4 border border-dashed border-slate-200">
            Upload a second version (v2) to compare revisions side by side.
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {[leftVer, rightVer].map((ver) => (
              <div key={ver.id} className="border border-slate-200 rounded-lg p-3 bg-slate-50 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-sm text-slate-900">
                    v{ver.version_number} · {ver.artwork_label}
                  </span>
                  <span className="text-xs font-medium px-2 py-0.5 rounded bg-white border border-slate-200">
                    {ver.status}
                  </span>
                </div>
                <img
                  src={ver.image_url}
                  alt={`v${ver.version_number}`}
                  className="w-full h-auto rounded border border-slate-200 bg-white"
                />
                <div className="space-y-1.5">
                  <div className="text-xs font-semibold text-slate-700">Findings:</div>
                  {ver.findings.map((f) => (
                    <div
                      key={f.id}
                      className={`text-xs px-2.5 py-1.5 rounded border ${
                        f.error_type === "NONE"
                          ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                          : "bg-rose-50 border-rose-200 text-rose-800"
                      }`}
                    >
                      <span className="font-semibold">[{f.error_type}]</span> {f.detail}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Tamper-Evident Cryptographic Audit Log */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="p-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3 bg-slate-50">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              {auditIntegrity.valid ? (
                <ShieldCheck className="w-4 h-4 text-emerald-600" />
              ) : (
                <ShieldAlert className="w-4 h-4 text-rose-600" />
              )}
              Tamper-Evident Approval History (SHA-256 Hash Chain)
            </h3>
            <p className="text-xs text-slate-600 mt-0.5">
              {auditIntegrity.reason} ({auditIntegrity.total_events} total DB events)
            </p>
          </div>
          <button
            type="button"
            onClick={onVerifyAudit}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-slate-300 bg-white hover:bg-slate-100 text-slate-800 transition"
          >
            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
            Re-verify Hash Chain
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
              <tr>
                <th className="px-3 py-2 font-semibold">#</th>
                <th className="px-3 py-2 font-semibold">Time</th>
                <th className="px-3 py-2 font-semibold">Event</th>
                <th className="px-3 py-2 font-semibold">Actor &amp; Role</th>
                <th className="px-3 py-2 font-semibold">Step Duration</th>
                <th className="px-3 py-2 font-semibold">Details / Comment</th>
                <th className="px-3 py-2 font-semibold">Entry Hash</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {auditEvents.map((ev) => (
                <tr key={ev.seq_no} className="hover:bg-slate-50">
                  <td className="px-3 py-2 font-mono text-slate-500">{ev.seq_no}</td>
                  <td className="px-3 py-2 whitespace-nowrap text-slate-600">
                    {new Date(ev.created_at).toLocaleString()}
                  </td>
                  <td className="px-3 py-2 font-semibold text-slate-800">{ev.event_type}</td>
                  <td className="px-3 py-2">
                    <div className="font-medium text-slate-900">{ev.actor_name}</div>
                    <div className="text-[11px] text-slate-500">{ev.actor_role}</div>
                  </td>
                  <td className="px-3 py-2 text-slate-700">
                    {formatDuration(ev.step_duration_sec)}
                  </td>
                  <td className="px-3 py-2 text-slate-700 max-w-xs">{ev.comment || "—"}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-500">
                    <span title={`prev: ${ev.prev_hash}\nentry: ${ev.entry_hash}`}>
                      {ev.entry_hash.slice(0, 12)}…
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
