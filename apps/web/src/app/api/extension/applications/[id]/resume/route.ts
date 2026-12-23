import { corsHeaders, emptyWithCors, jsonWithCors, resolveExtensionAuth } from "@/lib/extension-auth";
import { markdownToPdf, safePdfFilename } from "@/lib/resume-pdf";

export const dynamic = "force-dynamic";

export async function OPTIONS(request: Request) {
  return emptyWithCors(request);
}

export async function GET(request: Request, context: { params: Promise<{ id: string }> }) {
  const { id } = await context.params;
  const auth = await resolveExtensionAuth(request);
  if ("error" in auth) return jsonWithCors(request, { error: auth.error }, auth.status);
  const { data, error } = await auth.supabase.rpc("extension_resume_source", {
    p_application_id: id,
    p_token_hash: auth.tokenHash,
  });
  if (error) {
    const status = error.message.includes("not found") ? 404 : error.message.includes("not authenticated") ? 401 : 400;
    return jsonWithCors(request, { error: error.message }, status);
  }
  const source = (data ?? {}) as {
    resume_md?: string;
    filename?: string;
    storage_path?: string | null;
    extracted_text?: string;
  };
  let bytes: Uint8Array | null = null;
  let filename = safePdfFilename(source.filename || "resume.pdf");

  if ((source.resume_md || "").trim()) {
    bytes = markdownToPdf(source.resume_md || "");
    filename = safePdfFilename(`${filename.replace(/\.pdf$/i, "")}-tailored.pdf`);
  } else if (source.storage_path && !auth.tokenHash) {
    const download = await auth.supabase.storage.from("resumes").download(source.storage_path);
    if (!download.error && download.data) {
      bytes = new Uint8Array(await download.data.arrayBuffer());
    }
  }
  if (!bytes && (source.extracted_text || "").trim()) {
    bytes = markdownToPdf(source.extracted_text || "");
  }
  if (!bytes) return jsonWithCors(request, { error: "Resume PDF is not available" }, 404);

  return new Response(Buffer.from(bytes), {
    status: 200,
    headers: {
      ...corsHeaders(request),
      "Content-Type": "application/pdf",
      "Content-Disposition": `attachment; filename="${filename}"`,
      "Cache-Control": "no-store",
    },
  });
}
