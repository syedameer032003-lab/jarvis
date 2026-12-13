import React, { useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Download,
  FileCode2,
  FolderTree,
  Play,
  Search,
  Terminal,
  AlertTriangle,
} from "lucide-react";

interface JarvisFileInfo {
  path: string;
  size: number;
  category: string;
}

interface ProjectSummary {
  projectName: string;
  targetPlatform: string;
  sandboxOs: string;
  exeBuiltInSandbox: boolean;
  exeReason: string;
  fileCount: number;
  totalSourceBytes: number;
  zipAvailable: boolean;
  zipBytes: number;
  files: JarvisFileInfo[];
}

interface TestResult {
  passed: boolean;
  durationMs: number;
  output: string;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export default function App() {
  const [summary, setSummary] = useState<ProjectSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedCategory, setSelectedCategory] = useState<string>("all");
  const [selectedPath, setSelectedPath] = useState<string>("PROJECT_STATUS.md");
  const [fileContent, setFileContent] = useState<string>("");
  const [fileLoading, setFileLoading] = useState(false);
  const [testRunning, setTestRunning] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);

  useEffect(() => {
    let active = true;
    fetch("/api/jarvis/summary")
      .then((r) => {
        if (!r.ok) throw new Error(`Failed to load project summary (${r.status})`);
        return r.json();
      })
      .then((data: ProjectSummary) => {
        if (!active) return;
        setSummary(data);
        setLoading(false);
      })
      .catch((err: Error) => {
        if (!active) return;
        setError(err.message);
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!selectedPath) return;
    let active = true;
    setFileLoading(true);
    fetch(`/api/jarvis/file?path=${encodeURIComponent(selectedPath)}`)
      .then((r) => r.json())
      .then((data) => {
        if (!active) return;
        setFileContent(data.content ?? data.error ?? "");
        setFileLoading(false);
      })
      .catch(() => {
        if (!active) return;
        setFileContent("Failed to read file contents.");
        setFileLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selectedPath]);

  const categories = useMemo(() => {
    if (!summary) return ["all"];
    const set = new Set<string>(summary.files.map((f) => f.category));
    return ["all", ...Array.from(set).sort()];
  }, [summary]);

  const filteredFiles = useMemo(() => {
    if (!summary) return [];
    const q = searchQuery.trim().toLowerCase();
    return summary.files.filter((f) => {
      const catMatch = selectedCategory === "all" || f.category === selectedCategory;
      const qMatch = !q || f.path.toLowerCase().includes(q);
      return catMatch && qMatch;
    });
  }, [summary, searchQuery, selectedCategory]);

  const handleRunTests = async () => {
    setTestRunning(true);
    try {
      const resp = await fetch("/api/jarvis/run-tests", { method: "POST" });
      const data = (await resp.json()) as TestResult;
      setTestResult(data);
    } catch {
      setTestResult({
        passed: false,
        durationMs: 0,
        output: "Failed to invoke server Python test runner.",
      });
    } finally {
      setTestRunning(false);
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-200 p-8">
        <div className="max-w-7xl mx-auto space-y-4">
          <div className="h-10 w-72 bg-slate-900 rounded animate-pulse" />
          <div className="h-32 bg-slate-900 rounded animate-pulse" />
          <div className="h-96 bg-slate-900 rounded animate-pulse" />
        </div>
      </div>
    );
  }

  if (error || !summary) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-200 flex items-center justify-center p-8">
        <div className="max-w-lg w-full border border-red-800/60 bg-slate-900 rounded-lg p-6">
          <h1 className="text-lg font-semibold text-red-400">Distribution Server Unavailable</h1>
          <p className="mt-2 text-sm text-slate-300">{error ?? "Unable to load JARVIS project metadata."}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* Top Bar Contract: Breadcrumb / Title + Single Primary Action */}
      <header className="border-b border-slate-800 bg-slate-900/70 px-6 py-4">
        <div className="max-w-7xl mx-auto flex items-center justify-between gap-8">
          <div className="flex items-center gap-3 min-w-0">
            <span className="text-base font-bold tracking-tight text-white whitespace-nowrap shrink-0">
              PROJECT JARVIS
            </span>
            <span className="text-slate-600" aria-hidden="true">/</span>
            <span className="text-sm text-slate-400 truncate">
              Windows 11 Native Python &amp; PySide6 Release Package
            </span>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <a
              href="/api/download/jarvis.zip"
              download="JARVIS.zip"
              className="inline-flex items-center gap-2 px-4 py-2 text-sm font-semibold text-white bg-sky-600 hover:bg-sky-500 rounded-lg transition-colors whitespace-nowrap shrink-0"
            >
              <Download className="w-4 h-4" />
              Download JARVIS.zip ({formatBytes(summary.zipBytes)})
            </a>
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-7xl w-full mx-auto px-6 py-6 space-y-6">
        {/* Honest Environment & Delivery Notice */}
        <section className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 border border-slate-800 bg-slate-900 rounded-lg p-5">
            <div className="flex items-start gap-3">
              <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
              <div className="space-y-2">
                <h2 className="text-sm font-semibold text-white">
                  Native Windows Executable Packaging Notice
                </h2>
                <p className="text-sm text-slate-300 leading-relaxed">
                  {summary.exeReason}
                </p>
                <div className="pt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400 font-mono tabular-nums">
                  <span>Target: Windows 11 (IdeaPad Slim 3 / i5-13420H / 16 GB)</span>
                  <span aria-hidden="true">·</span>
                  <span>Build Entry: build.bat / build.ps1</span>
                  <span aria-hidden="true">·</span>
                  <span>Output: JARVIS\dist\JARVIS.exe</span>
                </div>
              </div>
            </div>
          </div>

          <div className="border border-slate-800 bg-slate-900 rounded-lg p-5 flex flex-col justify-between gap-4">
            <div className="grid grid-cols-2 gap-4">
              <div>
                <div className="text-xs text-slate-400">Source Files</div>
                <div className="mt-1 text-2xl font-semibold text-white font-mono tabular-nums">
                  {summary.fileCount}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-400">Archive Size</div>
                <div className="mt-1 text-2xl font-semibold text-white font-mono tabular-nums">
                  {formatBytes(summary.zipBytes)}
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={handleRunTests}
              disabled={testRunning}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 text-sm font-medium bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-700 rounded-lg transition-colors disabled:opacity-50 whitespace-nowrap"
            >
              <Play className="w-4 h-4 text-sky-400" />
              {testRunning ? "Running Python Unit Tests..." : "Run Python Verification Suite"}
            </button>
          </div>
        </section>

        {/* Live Test Output Panel when triggered */}
        {testResult && (
          <section className="border border-slate-800 bg-slate-900 rounded-lg p-5 space-y-3">
            <div className="flex items-center justify-between gap-4">
              <div className="flex items-center gap-2">
                <CheckCircle2
                  className={`w-4 h-4 ${testResult.passed ? "text-emerald-400" : "text-red-400"}`}
                />
                <h3 className="text-sm font-semibold text-white">
                  {testResult.passed ? "Python Verification Passed" : "Python Verification Failed"}
                </h3>
              </div>
              <span className="text-xs text-slate-400 font-mono tabular-nums">
                Duration: {testResult.durationMs} ms
              </span>
            </div>
            <pre className="p-4 bg-slate-950 border border-slate-800 rounded-md text-xs text-slate-300 overflow-x-auto max-h-60 font-mono leading-relaxed">
              {testResult.output}
            </pre>
          </section>
        )}

        {/* Windows Build Quick Steps */}
        <section className="border border-slate-800 bg-slate-900 rounded-lg p-5">
          <div className="flex items-center gap-2 mb-3">
            <Terminal className="w-4 h-4 text-sky-400" />
            <h2 className="text-sm font-semibold text-white">
              One-Click Build on Your Windows 11 Machine
            </h2>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-sm">
            <div className="bg-slate-950 border border-slate-800 rounded-md p-4">
              <div className="text-xs font-medium text-sky-400">01. Extract Archive</div>
              <p className="mt-1.5 text-slate-300">
                Download <code className="text-slate-100">JARVIS.zip</code> and extract the{" "}
                <code className="text-slate-100">JARVIS</code> folder to a local directory with Python 3.11 or 3.12 installed.
              </p>
            </div>
            <div className="bg-slate-950 border border-slate-800 rounded-md p-4">
              <div className="text-xs font-medium text-sky-400">02. Run build.bat</div>
              <p className="mt-1.5 text-slate-300">
                Double-click <code className="text-slate-100">build.bat</code> to create{" "}
                <code className="text-slate-100">.venv</code>, verify dependencies, run{" "}
                <code className="text-slate-100">pytest</code>, and invoke PyInstaller.
              </p>
            </div>
            <div className="bg-slate-950 border border-slate-800 rounded-md p-4">
              <div className="text-xs font-medium text-sky-400">03. Launch JARVIS.exe</div>
              <p className="mt-1.5 text-slate-300">
                Execute <code className="text-slate-100">JARVIS\dist\JARVIS.exe</code>. Persistent data and SQLite memory stay safely in{" "}
                <code className="text-slate-100">%LOCALAPPDATA%\JARVIS\</code>.
              </p>
            </div>
          </div>
        </section>

        {/* Native Project Source Explorer */}
        <section className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-stretch">
          <div className="lg:col-span-4 border border-slate-800 bg-slate-900 rounded-lg flex flex-col overflow-hidden h-[560px]">
            <div className="p-3 border-b border-slate-800 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="inline-flex items-center gap-2 text-xs font-semibold text-slate-200">
                  <FolderTree className="w-4 h-4 text-sky-400" />
                  Native Project Files ({filteredFiles.length})
                </span>
              </div>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Filter Python modules or scripts..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs bg-slate-950 border border-slate-800 rounded-md text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-sky-500"
                />
              </div>
              <div className="flex flex-wrap gap-1">
                {categories.slice(0, 8).map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setSelectedCategory(cat)}
                    className={`px-2 py-1 text-xs rounded transition-colors whitespace-nowrap ${
                      selectedCategory === cat
                        ? "bg-sky-600 text-white"
                        : "bg-slate-950 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    {cat}
                  </button>
                ))}
              </div>
            </div>

            <div className="flex-1 overflow-y-auto divide-y divide-slate-800/60">
              {filteredFiles.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400">
                  No files match your filter.
                </div>
              ) : (
                filteredFiles.map((file) => {
                  const active = file.path === selectedPath;
                  return (
                    <button
                      key={file.path}
                      type="button"
                      onClick={() => setSelectedPath(file.path)}
                      className={`w-full px-3 py-2 text-left flex items-center justify-between gap-2 text-xs transition-colors ${
                        active
                          ? "bg-sky-950/70 text-sky-300"
                          : "text-slate-300 hover:bg-slate-800/60"
                      }`}
                    >
                      <span className="truncate font-mono">{file.path}</span>
                      <span className="text-slate-500 font-mono tabular-nums shrink-0">
                        {formatBytes(file.size)}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          </div>

          <div className="lg:col-span-8 border border-slate-800 bg-slate-900 rounded-lg flex flex-col overflow-hidden h-[560px]">
            <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between gap-4">
              <span className="inline-flex items-center gap-2 text-xs font-mono text-slate-200 truncate">
                <FileCode2 className="w-4 h-4 text-sky-400 shrink-0" />
                JARVIS/{selectedPath}
              </span>
              <span className="text-xs text-slate-400 whitespace-nowrap shrink-0">
                Read-only source preview
              </span>
            </div>
            <div className="flex-1 overflow-auto bg-slate-950 p-4">
              {fileLoading ? (
                <div className="text-xs text-slate-400">Loading source file...</div>
              ) : (
                <pre className="text-xs text-slate-200 font-mono leading-relaxed whitespace-pre">
                  {fileContent}
                </pre>
              )}
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}
