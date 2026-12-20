import React, { useState } from "react";
import { Upload, X } from "lucide-react";
import type { Product, User } from "../types";

interface Props {
  open: boolean;
  onClose: () => void;
  currentUser: User;
  products: Product[];
  targetFamily?: { id: string; title: string; nextVersion: number; productCode: string | null } | null;
  onSubmit: (params: {
    file: File;
    title?: string;
    productCode?: string;
    familyId?: string;
  }) => Promise<void>;
}

export const UploadModal: React.FC<Props> = ({
  open,
  onClose,
  currentUser,
  products,
  targetFamily,
  onSubmit,
}) => {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [productCode, setProductCode] = useState(targetFamily?.productCode ?? "");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!open) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setError("Please select an artwork image (PNG/JPG/WEBP).");
      return;
    }
    setError(null);
    setSubmitting(true);
    try {
      await onSubmit({
        file,
        familyId: targetFamily?.id,
        title: title.trim() || undefined,
        productCode: productCode || undefined,
      });
      setFile(null);
      setTitle("");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xl w-full max-w-md overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              {targetFamily
                ? `Upload Version v${targetFamily.nextVersion}`
                : "Upload New Artwork"}
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Uploading as <span className="font-medium text-slate-700">{currentUser.name}</span>
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-slate-400 hover:text-slate-700 p-1 rounded"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {targetFamily ? (
            <div className="text-xs bg-indigo-50 border border-indigo-200 text-indigo-900 rounded-lg px-3 py-2">
              Uploading a new version for <strong>{targetFamily.title}</strong> restarts approvals
              from Step 1 (Design lead).
            </div>
          ) : (
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Artwork Title (optional — auto-detected from pack)
              </label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="e.g. Red Vine Face Serum"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Product Master SKU (optional — auto-matched via OCR)
            </label>
            <select
              value={productCode}
              onChange={(e) => setProductCode(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm bg-white"
            >
              <option value="">Auto-detect from artwork title</option>
              {products.map((p) => (
                <option key={p.product_code} value={p.product_code}>
                  {p.product_code} · {p.product_name} ({p.net_quantity}, ₹{p.mrp_inr})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">
              Artwork Image (Front &amp; Back PNG/JPG)
            </label>
            <input
              type="file"
              accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="block w-full text-xs text-slate-600 file:mr-3 file:py-2 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-indigo-50 file:text-indigo-700 hover:file:bg-indigo-100"
            />
          </div>

          {error && (
            <div className="text-xs font-medium text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
              {error}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-lg text-sm font-medium text-slate-700 hover:bg-slate-100"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-sm font-semibold bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <Upload className="w-4 h-4" />
              {submitting ? "Checking Artwork..." : "Upload & Run Check"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
