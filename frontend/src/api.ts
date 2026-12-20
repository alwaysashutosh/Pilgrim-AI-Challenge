import type {
  ArtworkFamilySummary,
  ArtworkVersion,
  AuditIntegrity,
  FamilyHistory,
  Product,
  User,
} from "./types";

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let msg = `Request failed (${resp.status})`;
    try {
      const err = await resp.json();
      if (err?.detail) msg = String(err.detail);
    } catch {
      // ignore non-json body
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  getUsers: () => apiFetch<User[]>("/api/users"),
  getProducts: () => apiFetch<Product[]>("/api/products"),
  getRules: () => apiFetch<Record<string, string>>("/api/rules"),
  getArtworks: () => apiFetch<ArtworkFamilySummary[]>("/api/artworks"),
  getFamilyHistory: (familyId: string) => apiFetch<FamilyHistory>(`/api/artworks/${familyId}`),
  verifyAudit: () => apiFetch<AuditIntegrity>("/api/audit/verify"),
  loadSampleDemo: () => apiFetch<FamilyHistory>("/api/demo/load-sample", { method: "POST" }),

  uploadArtwork: (params: {
    file: File;
    uploadedBy: string;
    familyId?: string;
    title?: string;
    productCode?: string;
  }) => {
    const form = new FormData();
    form.append("file", params.file);
    form.append("uploaded_by", params.uploadedBy);
    if (params.familyId) form.append("family_id", params.familyId);
    if (params.title) form.append("title", params.title);
    if (params.productCode) form.append("product_code", params.productCode);
    return apiFetch<ArtworkVersion>("/api/artworks/upload", {
      method: "POST",
      body: form,
    });
  },

  approveVersion: (versionId: string, actorId: string, comment?: string) =>
    apiFetch<ArtworkVersion>(`/api/versions/${versionId}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ actor_id: actorId, comment: comment || null }),
    }),

  rejectVersion: (versionId: string, actorId: string, comment: string) =>
    apiFetch<ArtworkVersion>(`/api/versions/${versionId}/reject`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ actor_id: actorId, comment }),
    }),
};
