import express from "express";
import fs from "fs";
import path from "path";
import { execFile } from "child_process";
import { promisify } from "util";
import { fileURLToPath } from "url";

const execFileAsync = promisify(execFile);
const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const JARVIS_ROOT = path.resolve(__dirname, "JARVIS");
const ZIP_PATH = path.resolve(__dirname, "public", "JARVIS.zip");
const SKIP_DIRS = new Set(["__pycache__", ".git", ".venv", "venv", "build", "dist", "data", "logs"]);

interface JarvisFileInfo {
  path: string;
  size: number;
  category: string;
}

function walkJarvisFiles(dir: string, acc: JarvisFileInfo[] = []): JarvisFileInfo[] {
  if (!fs.existsSync(dir)) return acc;
  const entries = fs.readdirSync(dir, { withFileTypes: true });
  for (const entry of entries) {
    if (SKIP_DIRS.has(entry.name)) continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkJarvisFiles(full, acc);
    } else if (entry.isFile() && !entry.name.endsWith(".pyc")) {
      const rel = path.relative(JARVIS_ROOT, full).replace(/\\/g, "/");
      const parts = rel.split("/");
      acc.push({
        path: rel,
        size: fs.statSync(full).size,
        category: parts.length > 1 ? parts[0] : "root",
      });
    }
  }
  return acc;
}

async function startServer() {
  const app = express();
  app.use(express.json());

  app.get("/api/jarvis/summary", (_req, res) => {
    const files = walkJarvisFiles(JARVIS_ROOT);
    const totalBytes = files.reduce((sum, f) => sum + f.size, 0);
    const zipExists = fs.existsSync(ZIP_PATH);
    const zipBytes = zipExists ? fs.statSync(ZIP_PATH).size : 0;

    res.json({
      projectName: "PROJECT JARVIS",
      targetPlatform: "Windows 11 (Python 3.11 / PySide6 / PyInstaller)",
      sandboxOs: `${process.platform} (${process.arch})`,
      exeBuiltInSandbox: false,
      exeReason:
        "This build container runs Linux without a Windows 11 / PyInstaller PE toolchain. Download JARVIS.zip and run build.bat on Windows 11 to produce JARVIS\\dist\\JARVIS.exe.",
      fileCount: files.length,
      totalSourceBytes: totalBytes,
      zipAvailable: zipExists,
      zipBytes,
      files: files.sort((a, b) => a.path.localeCompare(b.path)),
    });
  });

  app.get("/api/jarvis/file", (req, res) => {
    const relPath = typeof req.query.path === "string" ? req.query.path : "";
    if (!relPath) {
      res.status(400).json({ error: "Missing 'path' query parameter." });
      return;
    }
    const resolved = path.resolve(JARVIS_ROOT, relPath);
    if (!resolved.startsWith(JARVIS_ROOT + path.sep)) {
      res.status(403).json({ error: "Access denied outside JARVIS directory." });
      return;
    }
    if (!fs.existsSync(resolved) || !fs.statSync(resolved).isFile()) {
      res.status(404).json({ error: "File not found." });
      return;
    }
    if (resolved.endsWith(".ico")) {
      res.json({
        path: relPath,
        binary: true,
        size: fs.statSync(resolved).size,
        content: `[Binary Windows multi-resolution icon asset: ${fs.statSync(resolved).size} bytes]`,
      });
      return;
    }
    const content = fs.readFileSync(resolved, "utf-8");
    res.json({
      path: relPath,
      binary: false,
      size: Buffer.byteLength(content, "utf-8"),
      content,
    });
  });

  app.get("/api/download/jarvis.zip", (_req, res) => {
    if (!fs.existsSync(ZIP_PATH)) {
      res.status(404).json({ error: "JARVIS.zip archive has not been generated." });
      return;
    }
    res.download(ZIP_PATH, "JARVIS.zip");
  });

  app.post("/api/jarvis/run-tests", async (_req, res) => {
    const start = Date.now();
    try {
      const { stdout, stderr } = await execFileAsync(
        "python3",
        ["-m", "unittest", "discover", "-s", "JARVIS/tests", "-p", "test_*.py", "-v"],
        { cwd: __dirname, timeout: 20000 }
      );
      res.json({
        passed: true,
        durationMs: Date.now() - start,
        output: [stdout, stderr].filter(Boolean).join("\n"),
      });
    } catch (err: unknown) {
      const e = err as { stdout?: string; stderr?: string; message?: string };
      res.status(500).json({
        passed: false,
        durationMs: Date.now() - start,
        output: [e.stdout, e.stderr, e.message].filter(Boolean).join("\n"),
      });
    }
  });

  if (process.env.NODE_ENV !== "production") {
    const { createServer: createViteServer } = await import("vite");
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: "spa",
    });
    app.use(vite.middlewares);
  } else {
    app.use(express.static(path.resolve(__dirname, "dist")));
    app.use(express.static(path.resolve(__dirname, "public")));
    app.get("/{*splat}", (_req, res) => {
      res.sendFile(path.resolve(__dirname, "dist", "index.html"));
    });
  }

  const port = 3000;
  app.listen(port, "0.0.0.0", () => {
    console.log(`JARVIS Distribution Server listening on http://0.0.0.0:${port}`);
  });
}

startServer();
