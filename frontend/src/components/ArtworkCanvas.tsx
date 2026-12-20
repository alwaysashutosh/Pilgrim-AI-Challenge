import React, { useState } from "react";
import { ZoomIn, ZoomOut } from "lucide-react";
import type { CheckFinding } from "../types";

interface Props {
  imageUrl: string;
  alt: string;
  findings: CheckFinding[];
  selectedFindingId: number | null;
  onSelectFinding: (id: number | null) => void;
}

export const ArtworkCanvas: React.FC<Props> = ({
  imageUrl,
  alt,
  findings,
  selectedFindingId,
  onSelectFinding,
}) => {
  const [dims, setDims] = useState<{ w: number; h: number }>({ w: 1204, h: 956 });
  const [zoomed, setZoomed] = useState(false);

  const boxedFindings = findings
    .map((f, idx) => ({ finding: f, num: idx + 1 }))
    .filter(({ finding }) => finding.bbox && finding.error_type !== "NONE");

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden flex flex-col">
      <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-600">
            Artwork Preview &amp; Defect Pins
          </span>
          {boxedFindings.length > 0 && (
            <span className="text-xs px-2 py-0.5 rounded-full bg-rose-100 text-rose-700 font-medium">
              {boxedFindings.length} pinned region{boxedFindings.length > 1 ? "s" : ""}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={() => setZoomed((z) => !z)}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 hover:text-slate-900 px-2.5 py-1 rounded-md border border-slate-200 bg-white hover:bg-slate-100 transition"
        >
          {zoomed ? <ZoomOut className="w-3.5 h-3.5" /> : <ZoomIn className="w-3.5 h-3.5" />}
          {zoomed ? "Fit to Panel" : "Inspect 100%"}
        </button>
      </div>

      <div className={`p-3 bg-slate-100 overflow-auto ${zoomed ? "max-h-[680px]" : ""}`}>
        <div
          className="relative mx-auto inline-block shadow-md rounded border border-slate-300 bg-white"
          style={{ width: zoomed ? `${dims.w}px` : "100%" }}
        >
          <img
            src={imageUrl}
            alt={alt}
            onLoad={(e) => {
              const img = e.currentTarget;
              if (img.naturalWidth && img.naturalHeight) {
                setDims({ w: img.naturalWidth, h: img.naturalHeight });
              }
            }}
            className="block w-full h-auto select-none"
          />

          {boxedFindings.length > 0 && (
            <svg
              viewBox={`0 0 ${dims.w} ${dims.h}`}
              className="absolute inset-0 w-full h-full pointer-events-none"
            >
              {boxedFindings.map(({ finding, num }) => {
                const [x1, y1, x2, y2] = finding.bbox!;
                const isSelected = selectedFindingId === finding.id;
                const pad = 6;
                const rx = Math.max(0, x1 - pad);
                const ry = Math.max(0, y1 - pad);
                const rw = Math.max(16, x2 - x1 + pad * 2);
                const rh = Math.max(16, y2 - y1 + pad * 2);
                return (
                  <g
                    key={finding.id}
                    className="pointer-events-auto cursor-pointer"
                    onClick={() => onSelectFinding(isSelected ? null : finding.id)}
                  >
                    <rect
                      x={rx}
                      y={ry}
                      width={rw}
                      height={rh}
                      rx={4}
                      fill={isSelected ? "rgba(225, 29, 72, 0.18)" : "rgba(225, 29, 72, 0.08)"}
                      stroke={isSelected ? "#be123c" : "#e11d48"}
                      strokeWidth={isSelected ? 4 : 2.5}
                    />
                    <circle
                      cx={rx}
                      cy={ry}
                      r={13}
                      fill={isSelected ? "#9f1239" : "#e11d48"}
                    />
                    <text
                      x={rx}
                      y={ry + 4}
                      textAnchor="middle"
                      fill="#ffffff"
                      fontSize="12"
                      fontWeight="bold"
                    >
                      {num}
                    </text>
                  </g>
                );
              })}
            </svg>
          )}
        </div>
      </div>
    </div>
  );
};
