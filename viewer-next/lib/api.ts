"use client";
/** REST client for studiod (control plane). Base from ?api= or default. */

export function apiBase(): string {
  if (typeof window === "undefined") return "http://127.0.0.1:8500";
  return new URLSearchParams(window.location.search).get("api") ?? "http://127.0.0.1:8500";
}

async function req(path: string, init?: RequestInit) {
  const r = await fetch(apiBase() + path, {
    headers: { "Content-Type": "application/json" }, ...init,
  });
  return r.json();
}

export interface ProjectStatus {
  name: string;
  home: string;
  scenario: string;
  run_opts?: { llm?: string; model?: string; yes?: boolean };
  status: { state: string; pid?: number; gates?: Array<Record<string, unknown>>;
            approved?: string[]; error?: string };
}

export const getProjects = (): Promise<ProjectStatus[]> => req("/projects");
export const getScenarios = (): Promise<Array<{ name: string; description: string }>> =>
  req("/scenarios");
export const createProject = (body: Record<string, unknown>) =>
  req("/projects", { method: "POST", body: JSON.stringify(body) });
export const runProject = (name: string, body: Record<string, unknown>) =>
  req(`/projects/${name}/run`, { method: "POST", body: JSON.stringify(body) });
export const approveProject = (name: string) =>
  req(`/projects/${name}/approve`, { method: "POST" });
export const rejectProject = (name: string) =>
  req(`/projects/${name}/reject`, { method: "POST" });
export const stopProject = (name: string) =>
  req(`/projects/${name}/stop`, { method: "POST" });
export const getProjectFile = (name: string, path: string) =>
  req(`/projects/${name}/file?path=${encodeURIComponent(path)}`);

export interface ProjectReport {
  name: string;
  status: { state: string };
  artifacts?: Array<{ key: string; path: string; status: string; by: string;
                      reviewed_by?: string; versions: number }>;
  agents?: Array<{ id: string; events: number }>;
  workspace?: string[];
  knowledge?: { nodes: number; edges: number; html: string };
}
export const getReport = (name: string): Promise<ProjectReport> =>
  req(`/projects/${name}/report`);
