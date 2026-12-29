"""Methods for model service, shared by the desktop and legacy service."""
from __future__ import annotations

import tara.service_dependencies as svc
from tara import host_jobs


class ModelServiceMixin:
    def model_setup_snapshot(self, *, check_usage: bool = True) -> dict:
        """Show detected requirements, adapter status, and optional Hub authentication."""
        result = svc.model_setup_catalog(self.settings.data)
        token_file = svc.Path.home() / ".cache" / "huggingface" / "token"
        result["huggingface_auth_configured"] = bool(
            svc.os.environ.get("HF_TOKEN") or svc.os.environ.get("HUGGINGFACE_HUB_TOKEN") or token_file.is_file()
        )
        # Curated split GGUFs no longer use Ollama. Old failed pulls cannot
        # resume through that runtime and should not appear as current errors.
        curated_gguf_ids = {f"ollama:{item['id']}" for item in result.get("text_models", []) if item.get("gguf")}
        visible_jobs = [job for job in self.model_install_jobs.values()
                        if not (job.get("kind") == "ollama_pull" and job.get("model_id") in curated_gguf_ids)]
        # Host job IDs are random, so their map order is not chronological.
        # Only show a live operation here; historical attempts belong in Activity.
        latest_job = next((job for job in visible_jobs if job.get("status") in {"queued", "running", "cancelling"}), None)
        result["active_install"] = ({key: value for key, value in latest_job.items() if key not in {"target", "retry_payload"}} if latest_job else None)
        if result["active_install"] is not None:
            result["active_install"]["resumable"] = bool(latest_job.get("retry_payload"))
        result["installer_runtime"] = str(svc.Path(self.settings.data.get("ltx_runtime_path") or svc.DEFAULT_LTX_CLI).expanduser().parent)
        text_models = svc.available_ollama_model_info(self.settings)
        selected_is_llama = self.settings.model.startswith("llama.cpp:")
        selected_is_configured = self.settings.model.startswith("runtime:")
        from tara.runtime_catalog import local_runtimes
        configured = local_runtimes().get(self.settings.model, {}) if selected_is_configured else {}
        selected_llama_id = self.settings.model.removeprefix("llama.cpp:") if selected_is_llama else ""
        registered_llama_models = svc.llama_cpp_models(self.settings)
        running_models = self._running_ollama_models() if check_usage else None
        llama_running_models = (
            self.model_provider.running_models()
            if check_usage and selected_is_llama else None
        )
        result["text_model"] = {
            "runner_installed": bool(svc.shutil.which("ollama") or svc.Path("/opt/homebrew/bin/ollama").is_file() or svc.Path("/Applications/Ollama.app/Contents/Resources/ollama").is_file()),
            "selected": self.settings.model,
            "available": bool(configured.get("ready")) if selected_is_configured else
                         (any(item["id"] == selected_llama_id for item in registered_llama_models)
                          if selected_is_llama else any(item["name"] == self.settings.model for item in text_models)),
            "installed_models": [item["name"] for item in text_models],
            "model_refs": {item["name"]: f"llama.cpp:{item['id']}" for item in registered_llama_models},
            "llama_installed": bool(svc.os.environ.get("TARA_LLAMA_SERVER") and svc.Path(svc.os.environ["TARA_LLAMA_SERVER"]).is_file()) or bool(svc.shutil.which("llama-server")),
            "running_models": sorted(running_models) if running_models is not None else None,
            "usage_status_verified": running_models is not None,
            "suggested": result.get("text_models", []),
            "provider": "configured local engine" if selected_is_configured else "llama.cpp" if selected_is_llama else "ollama",
        }
        result["llama_cpp"] = {
            "runtime_installed": bool(self.settings.data.get("llama_server_path") or svc.shutil.which("llama-server")),
            "models": registered_llama_models,
            "selected": selected_llama_id,
            "running_models": sorted(llama_running_models) if llama_running_models is not None else [],
        }
        return result

    def model_licence_catalog(self) -> dict:
        from tara.model_licences import licence_catalog
        return licence_catalog(self.settings.data)

    def accept_model_licence(self, data: dict) -> dict:
        from tara.model_licences import (byom_models, licence_for,
                                         public_entry, record_acceptance)
        model_id = str((data or {}).get("model_id") or "").strip()
        if not model_id:
            raise ValueError("Choose a model whose licence you are accepting.")
        if (data or {}).get("accepted_terms") is not True:
            raise ValueError("Review the licence notice and confirm acceptance.")
        entry = next((item for item in byom_models(self.settings.data)
                      if item.get("id") == model_id), None) or licence_for(model_id)
        record_acceptance(self.settings.data, entry)
        self.settings.save()
        return {"accepted": True, "licence": public_entry(self.settings.data, entry)}

    def register_byom_model(self, data: dict) -> dict:
        from tara.model_licences import register_byom
        result = register_byom(self.settings.data, data or {})
        if result.get("registered"):
            self.settings.save()
        return result

    def start_model_install(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Choose a supported Tara model to install.")
        model_catalog = svc.model_setup_catalog(self.settings.data)
        if data.get("model_id") == "stable_audio_3_small_sfx":
            from tara import stable_audio
            if data.get("accepted_terms") is not True:
                raise ValueError("Review the Stability AI and Gemma terms before downloading.")
            from tara.model_licences import licence_for, record_acceptance
            record_acceptance(self.settings.data, licence_for("stable_audio_3_small_sfx"))
            record_acceptance(self.settings.data, licence_for("t5gemma"))
            self.settings.save()
            specs = model_catalog["specifications"]
            if specs["platform"] != "Darwin" or specs["architecture"] != "arm64":
                raise ValueError("This audio adapter requires Apple Silicon macOS.")
            if specs["memory_gb"] < 8 or specs["free_disk_gb"] < 12:
                raise ValueError("Stable Audio needs at least 8 GB memory and about 12 GB free disk.")
            if stable_audio.ready():
                raise ValueError("Stable Audio 3 Small SFX is already installed.")
            token = svc.Path.home() / ".cache" / "huggingface" / "token"
            if not (svc.os.environ.get("HF_TOKEN") or svc.os.environ.get("HUGGING_FACE_HUB_TOKEN") or token.is_file()):
                raise ValueError("Accept the model terms on Hugging Face and sign in with hf auth login before downloading.")
            commands = stable_audio.install_commands()
            with self.lock:
                if any(j.get("status") in {"queued", "running", "cancelling"} for j in self.model_install_jobs.values()):
                    raise ValueError("A model download is already in progress.")
                job_id = host_jobs.create("model", data.get("_host_ticket"))
                job = {"job_id": job_id, "model_id": data["model_id"], "model_name": "Stable Audio 3 Small SFX",
                       "kind": "stable_audio", "status": "queued", "phase": "preflight", "progress_percent": 2,
                       "progress": "Preparing audio installation", "retry_payload": {"model_id": data["model_id"], "accepted_terms": True}}
                self.model_install_jobs[job_id] = job
                self._persist_model_install_jobs()
            svc.threading.Thread(target=self._run_stable_audio_install, args=(job_id, commands), daemon=True).start()
            return {k: v for k, v in job.items() if k != "retry_payload"}
        if any(data.get("model_id") == f"ollama:{item['id']}" and item.get("gguf")
               for item in model_catalog.get("text_models", [])):
            raise ValueError("This split GGUF requires llama.cpp. Download it from Recommended chat models.")
        allowed_text_models = {f"ollama:{item['id']}": item for item in model_catalog.get("text_models", []) if item.get("adapter_available")}
        if data.get("model_id") == "hf_gguf":
            return self._start_discovered_gguf_install(data, model_catalog)
        if data.get("model_id") not in {"ltx23_mlx_q4", "ltx25_mlx_q8", *allowed_text_models}:
            raise ValueError("Choose a supported Tara video model to install.")
        model_id = data["model_id"]
        if model_id in allowed_text_models:
            model_info = allowed_text_models[model_id]
            specs = model_catalog["specifications"]
            ollama = svc.ollama_for(self.settings).executable
            if not ollama:
                raise ValueError("Install Ollama from https://ollama.com/download/mac, then reopen Tara to install a chat model.")
            if specs["memory_gb"] < model_info["memory_gb"] or specs["free_disk_gb"] < model_info["size_gb"] + 2:
                raise ValueError(f"This machine needs {model_info['memory_gb']} GB memory and {model_info['size_gb'] + 2} GB free disk for {model_info['name']}.")
            if model_info["name"] in svc.available_ollama_models(self.settings):
                raise ValueError("This text model is already installed.")
            job_id = host_jobs.create("model", data.get("_host_ticket"))
            job = {"job_id": job_id, "model_id": model_id, "model_name": model_info["name"], "status": "queued", "phase": "preflight", "progress_percent": 2,
                   "progress": f"Checking requirements and preparing {model_info['name']}…", "download_gb": model_info["size_gb"]}
            with self.lock:
                if any(item.get("status") in {"queued", "running"} for item in self.model_install_jobs.values()):
                    raise ValueError("A model download is already in progress.")
                job.update(kind="ollama_pull", retry_payload={"model_id": model_id, "accepted_terms": True})
                self.model_install_jobs[job_id] = job
                self._persist_model_install_jobs()
            svc.threading.Thread(target=self._run_ollama_model_install, args=(job_id, ollama, model_info["name"]), daemon=True).start()
            return dict(job)
        if data.get("accepted_terms") is not True:
            raise ValueError("Review the selected model license and confirm before downloading.")
        from tara.model_licences import licence_for, record_acceptance
        record_acceptance(self.settings.data, licence_for(model_id))
        model = next(item for item in model_catalog["models"] if item["id"] == model_id)
        if model.get("installer") == "huggingface_bucket_sync":
            bucket_id = str(data.get("bucket_id") or model.get("bucket_id") or "").strip()
            if not svc.re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", bucket_id):
                raise ValueError("Enter a Hugging Face bucket ID in namespace/name format.")
            model["bucket_id"] = bucket_id
        if not model["compatible"]:
            raise ValueError("Tara blocked this install because this machine does not meet the model requirements: " + " ".join(model["issues"]))
        if model["installed"]:
            raise ValueError("This model pack is already installed.")
        token_file = svc.Path.home() / ".cache" / "huggingface" / "token"
        if not (svc.os.environ.get("HF_TOKEN") or svc.os.environ.get("HUGGINGFACE_HUB_TOKEN") or token_file.is_file()):
            raise ValueError("This Hugging Face model is access-gated. Sign in and accept its license, then run `hf auth login` in Tara’s MLX runtime before downloading.")
        if model_id == "ltx25_mlx_q8":
            self.settings.data["ltx25_terms_acknowledged"] = svc.time.time()
        elif model_id == "ltx23_mlx_q4":
            svc.acknowledge_model_terms(self.settings, {"ltx": True, "gemma": True})
        if model.get("installer") == "huggingface_bucket_sync":
            self.settings.data.setdefault("model_sources", {})[model_id] = model["bucket_id"]
            self.settings.save()
        cli_path = svc.Path(str(self.settings.data.get("ltx_runtime_path") or svc.DEFAULT_LTX_CLI)).expanduser()
        hf_cli = cli_path.parent / "hf"
        if not hf_cli.is_file():
            raise ValueError("The Hugging Face download adapter is missing from Tara’s isolated MLX runtime.")
        output = svc.Path(model["default_path"]).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        job_id = host_jobs.create("model", data.get("_host_ticket"))
        job = {"job_id": job_id, "model_id": model_id, "model_name": model["name"], "status": "queued", "phase": "preflight", "progress_percent": 2,
               "progress": f"Checking requirements and preparing {model['name']}…", "download_gb": model["size_gb"], "target": str(output)}
        with self.lock:
            if any(item.get("status") in {"queued", "running"} for item in self.model_install_jobs.values()):
                raise ValueError("A model download is already in progress.")
            job.update(kind="huggingface_snapshot", retry_payload={"model_id": model_id, "accepted_terms": True, **({"bucket_id": model.get("bucket_id")} if model.get("bucket_id") else {})})
            self.model_install_jobs[job_id] = job
            self._persist_model_install_jobs()
        thread = svc.threading.Thread(
            target=self._run_model_install,
            args=(job_id, hf_cli, model.get("repo", ""), model.get("revision", ""), output, model_id,
                  model.get("installer", "huggingface_snapshot"), model.get("bucket_id", "")),
            daemon=True,
        )
        thread.start()
        return {key: value for key, value in job.items() if key != "target"}

    def _run_stable_audio_install(self, job_id, commands):
        from tara import stable_audio
        try:
            stable_audio.ROOT.mkdir(parents=True, exist_ok=True)
            stable_audio.VENV.parent.mkdir(parents=True, exist_ok=True)
            for index, (label, command) in enumerate(commands):
                self._update_model_install(job_id, status="running", phase="download",
                                           progress=label + "…", progress_percent=(5, 20, 55)[index])
                process = svc.subprocess.Popen(command, stdout=svc.subprocess.PIPE, stderr=svc.subprocess.STDOUT,
                                               text=True, bufsize=1, start_new_session=True)
                with self.lock:
                    self._model_install_processes[job_id] = process
                    if self.model_install_jobs[job_id].get("status") == "cancelling":
                        self._terminate_model_process(process)
                last_update = 0
                for line in process.stdout:
                    match = svc.re.search(r"(\d+(?:\.\d+)?)\s*%", line)
                    if index == 2 and match and svc.time.monotonic() - last_update > 2:
                        self._update_model_install(job_id, progress=label + "…",
                            progress_percent=min(90, 55 + round(float(match.group(1)) * 0.35)))
                        last_update = svc.time.monotonic()
                if process.wait() != 0:
                    raise RuntimeError(label + " failed. Check network access, Hugging Face license approval and available disk space, then retry.")
            if not stable_audio.ready():
                raise RuntimeError("The audio runtime was not ready after installation.")
            self._update_model_install(job_id, status="complete", phase="ready", progress_percent=100,
                                       progress="Stable Audio 3 Small SFX is ready for ambient video sounds.")
        except Exception as exc:
            with self.lock:
                job = self.model_install_jobs[job_id]
                cancelled = job.get("status") == "cancelling"
            self._update_model_install(job_id, status="cancelled" if cancelled else "failed",
                progress="Installation cancelled. Retry to resume cached downloads." if cancelled else str(exc))
        finally:
            with self.lock:
                self._model_install_processes.pop(job_id, None)

    def _start_discovered_gguf_install(self, data: dict, model_catalog: dict) -> dict:
        """Pull a reviewed, permissively licensed Hugging Face GGUF through Ollama."""
        repo = str(data.get("repo") or "").strip()
        quant = str(data.get("quant") or "").upper()
        if not svc.re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("Choose a valid Hugging Face model repository.")
        if not svc.re.fullmatch(r"(?:Q[2-8](?:_K(?:_[SML])?|_[0-9])|IQ[1-4]_[A-Z]{1,3})", quant):
            raise ValueError("Choose a supported GGUF quantization from the catalog.")
        report = self.settings.data.get("model_discovery_report") or {}
        candidate = next((item for item in report.get("candidates", []) if item.get("id") == repo and item.get("task") in {"Text generation", "Image-text-to-text"}), None)
        variant = next((item for item in (candidate or {}).get("gguf_variants", []) if item.get("quant") == quant), None)
        if not candidate or candidate.get("task") not in {"Text generation", "Image-text-to-text"} or not variant or candidate.get("license") not in svc.PERMISSIVE_LICENSES:
            raise ValueError("This GGUF is not in Tara’s verified open-model catalog. Refresh discovery and review its model card first.")
        if data.get("accepted_terms") is not True:
            raise ValueError("Review the model card and license, then confirm before downloading.")
        model_name = f"hf.co/{repo}:{quant}"
        specs = model_catalog["specifications"]
        size_bytes = int(variant.get("size_bytes") or candidate.get("estimated_storage_bytes") or 0)
        if size_bytes <= 0:
            raise ValueError("Tara could not estimate this quantization’s download size, so it cannot safely check memory and disk requirements.")
        size_gb = max(0.1, round(size_bytes / (1024 ** 3), 1))
        minimum_memory = max(4, int(size_gb * 1.25 + 2.99))
        if not specs["ollama_available"]:
            raise ValueError("Install and open Ollama, then return to Tara to download this model.")
        if specs["memory_gb"] < minimum_memory:
            raise ValueError(f"This model needs about {minimum_memory} GB of unified memory for its selected quantization; this machine has {specs['memory_gb']} GB.")
        if specs["free_disk_gb"] < size_gb + 2:
            raise ValueError(f"This model needs about {size_gb + 2} GB of free disk for download and installation.")
        if model_name in svc.available_ollama_models(self.settings):
            raise ValueError("This model is already installed in Ollama.")
        ollama = next((path for path in (svc.shutil.which("ollama"), "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama", "/Applications/Ollama.app/Contents/Resources/ollama") if path and svc.Path(path).is_file()), None)
        if not ollama:
            raise ValueError("Tara could not locate the Ollama command-line tool. Reinstall or open Ollama, then try again.")
        job_id = host_jobs.create("model", data.get("_host_ticket"))
        job = {"job_id": job_id, "model_id": f"hf_gguf:{repo}:{quant}", "model_name": model_name, "kind": "ollama_pull", "status": "queued", "phase": "preflight", "progress_percent": 2,
               "progress": f"Checking requirements and preparing {model_name}…", "download_gb": size_gb,
               "retry_payload": {"model_id": "hf_gguf", "repo": repo, "quant": quant, "accepted_terms": True}}
        with self.lock:
            if any(item.get("status") in {"queued", "running", "cancelling"} for item in self.model_install_jobs.values()):
                raise ValueError("A model download is already in progress.")
            self.model_install_jobs[job_id] = job
            self._persist_model_install_jobs()
        svc.threading.Thread(target=self._run_ollama_model_install, args=(job_id, svc.Path(ollama), model_name), daemon=True).start()
        return {key: value for key, value in job.items() if key not in {"target", "retry_payload"}}

    def _load_model_install_jobs(self) -> dict[str, dict]:
        if svc.os.environ.get("TARA_TAURI_WORKER") == "1":
            return host_jobs.model_jobs()
        try:
            payload = svc.json.loads(self.model_install_state_path.read_text(encoding="utf-8"))
            jobs = payload.get("jobs", {}) if isinstance(payload, dict) else {}
            return {str(key): value for key, value in jobs.items() if isinstance(value, dict)}
        except (OSError, svc.json.JSONDecodeError, AttributeError, TypeError):
            return {}

    def _persist_model_install_jobs(self) -> None:
        """Atomically checkpoint transfer jobs; Ollama/HF retain partial blobs for restart recovery."""
        if svc.os.environ.get("TARA_TAURI_WORKER") == "1":
            for job in self.model_install_jobs.values():
                status = job.get("status", "queued")
                if status == "uninstalling":
                    status = "running"
                details = {key: value for key, value in job.items() if key in {
                    "job_id", "model_id", "model_name", "kind", "phase", "progress",
                    "progress_percent", "download_gb", "retry_payload", "target", "status", "resumable",
                }}
                host_jobs.transition(job["job_id"], status, details)
            return
        try:
            self.model_install_state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {"version": 1, "jobs": dict(list(self.model_install_jobs.items())[-30:])}
            temporary = self.model_install_state_path.with_suffix(".tmp")
            temporary.write_text(svc.json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
            try:
                temporary.chmod(0o600)
            except OSError:
                pass
            svc.os.replace(temporary, self.model_install_state_path)
        except OSError:
            # Downloads remain valid even if progress metadata cannot be checkpointed.
            pass

    def _update_model_install(self, job_id: str, **fields) -> None:
        with self.lock:
            if job_id in self.model_install_jobs:
                self.model_install_jobs[job_id].update(fields)
                self._persist_model_install_jobs()

    def _update_model_pull_progress(self, job_id: str, message: str) -> None:
        current = self.model_install_jobs.get(job_id, {})
        percent = int(current.get("progress_percent", 10))
        phase = "download"
        lowered = message.lower()
        match = svc.re.search(r"(\d+(?:\.\d+)?)\s*%", message)
        if match:
            percent = max(percent, min(83, 10 + round(float(match.group(1)) * 0.73)))
        if any(word in lowered for word in ("verifying", "verified", "digest")):
            phase, percent = "verify", max(percent, 86)
        if any(word in lowered for word in ("writing manifest", "success")):
            phase, percent = "configure", max(percent, 94)
        self._update_model_install(job_id, progress=message[-400:], phase=phase, progress_percent=min(percent, 98))

    def _mark_interrupted_model_installs(self) -> None:
        changed = False
        for job in self.model_install_jobs.values():
            if job.get("status") in {"queued", "running", "cancelling"}:
                job.update(status="interrupted", progress="Tara restarted during this transfer. Your partial download is retained; resume to continue.")
                changed = True
            elif job.get("status") == "uninstalling":
                job.update(status="interrupted", progress="Tara restarted during removal. Check the installed model list before retrying.")
                changed = True
        if changed:
            self._persist_model_install_jobs()

    def _run_ollama_model_install(self, job_id: str, ollama: svc.Path | str | None, model_name: str) -> None:
        try:
            provider = svc.OllamaProvider(self.settings.ollama_host, executable=ollama) if ollama else self.model_provider
            def progress(message: str) -> bool:
                with self.lock:
                    job = self.model_install_jobs.get(job_id)
                    if not job or job.get("status") == "cancelling":
                        return False
                    if job.get("status") == "queued":
                        job.update(status="running", phase="download", progress_percent=max(10, int(job.get("progress_percent", 0))), progress=f"Downloading {model_name} from Ollama…")
                    if message:
                        self._update_model_pull_progress(job_id, message)
                    return True
            def track_process(process: svc.subprocess.Popen | None) -> None:
                with self.lock:
                    if process is None:
                        self._model_install_processes.pop(job_id, None)
                    else:
                        self._model_install_processes[job_id] = process
                    if process and self.model_install_jobs.get(job_id, {}).get("status") == "cancelling":
                        self._terminate_model_process(process)
            provider.install(model_name, on_progress=progress, on_process=track_process)
            self._update_model_install(job_id, phase="verify", progress_percent=88, progress="Verifying that Ollama completed and registered the model…")
            if model_name not in svc.available_ollama_models(self.settings):
                raise RuntimeError("Ollama finished the transfer but Tara could not find the installed model in its local model list.")
            self._update_model_install(job_id, phase="configure", progress_percent=95, progress="Selecting the verified model for Tara chat and adapting its context window…")
            self.settings.data["model"] = model_name
            self.settings.data.setdefault("model_capabilities", {})["text_generation"] = f"ollama:{model_name}"
            self._adapt_context_window_to_active_model()
            self.settings.save()
            self.activate_model_runtime()
            with self.lock:
                self.model_install_jobs[job_id].update(status="complete", phase="ready", progress_percent=100, progress=f"{model_name} is installed, configured, and ready for Tara chat without restarting.")
                self._persist_model_install_jobs()
        except Exception as exc:
            with self.lock:
                if job_id in self.model_install_jobs:
                    current = self.model_install_jobs[job_id]
                    if current.get("status") == "cancelling":
                        current.update(status="cancelled", progress="Download cancelled. Partial files can resume on the next attempt.")
                    else:
                        current.update(status="failed", progress=str(exc)[-800:])
                    self._persist_model_install_jobs()
        finally:
            with self.lock:
                self._model_install_processes.pop(job_id, None)

    @staticmethod
    def _terminate_model_process(process: svc.subprocess.Popen) -> None:
        """Stop the installer process group so transfer helpers do not outlive Tara."""
        if process.poll() is not None:
            return
        try:
            svc.os.killpg(process.pid, svc.signal.SIGTERM)
        except (OSError, ProcessLookupError):
            process.terminate()

    def _run_model_install(
        self, job_id: str, hf_cli: svc.Path, repo: str, revision: str, output: svc.Path,
        model_id: str, installer: str = "huggingface_snapshot", bucket_id: str = "",
    ) -> None:
        try:
            if installer == "huggingface_bucket_sync":
                if not bucket_id or "/" not in bucket_id:
                    raise RuntimeError("The Hugging Face bucket source is missing or invalid.")
                command = [str(hf_cli), "buckets", "sync", f"hf://buckets/{bucket_id}", str(output), "--verbose"]
                initial_progress = f"Syncing the MLX model pack from Hugging Face bucket {bucket_id}…"
            else:
                command = [str(hf_cli), "download", repo, "--revision", revision, "--local-dir", str(output)]
                if model_id == "ltx23_mlx_q4":
                    # Install only Tara's minimal LTX-2.3 runtime pack. The
                    # full repository also contains dev/1.1 transformers and
                    # training LoRAs that this local generation path does not use.
                    for pattern in (
                        "transformer-distilled.safetensors",
                        "connector.safetensors",
                        "vae_encoder.safetensors",
                        "vae_decoder.safetensors",
                        "audio_vae.safetensors",
                        "vocoder.safetensors",
                        "spatial_upscaler_x2_v1_1.safetensors",
                        "*.json",
                    ):
                        command.extend(["--include", pattern])
                initial_progress = "Downloading pinned model components from Hugging Face…"
            process = svc.subprocess.Popen(command, stdout=svc.subprocess.PIPE, stderr=svc.subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
            with self.lock:
                self._model_install_processes[job_id] = process
                if self.model_install_jobs[job_id].get("status") == "cancelling":
                    self._terminate_model_process(process)
                else:
                    self.model_install_jobs[job_id].update(status="running", phase="download", progress_percent=max(10, int(self.model_install_jobs[job_id].get("progress_percent", 0))), progress=initial_progress)
                    self._persist_model_install_jobs()
            assert process.stdout is not None
            for line in process.stdout:
                message = line.strip()
                if message:
                    with self.lock:
                        if job_id in self.model_install_jobs:
                            match = svc.re.search(r"(\d+(?:\.\d+)?)\s*%", message)
                            current = int(self.model_install_jobs[job_id].get("progress_percent", 10))
                            percent = max(current, min(83, 10 + round(float(match.group(1)) * 0.73))) if match else current
                            self.model_install_jobs[job_id].update(progress=message[-400:], progress_percent=percent)
                            self._persist_model_install_jobs()
            code = process.wait()
            if code:
                if installer == "huggingface_bucket_sync":
                    raise RuntimeError("Hugging Face bucket sync failed. Confirm the saved token has read access to the selected bucket; partial files can be resumed.")
                raise RuntimeError("Hugging Face download failed. Confirm your account has access and run `hf auth login` in Tara’s MLX runtime. The partial download can be resumed.")
            self._update_model_install(job_id, phase="verify", progress_percent=88, progress="Checking downloaded model files and integrity…")
            self.settings.data["ltx25_model_path" if model_id == "ltx25_mlx_q8" else "ltx_model_path"] = str(output)
            self.settings.save()
            installed = next(item for item in svc.model_registry(self.settings.data) if item["id"] == model_id)
            if not installed["weights_available"]:
                raise RuntimeError("The downloaded model pack did not pass Tara’s integrity checks. Partial files remain available for diagnosis or retry.")
            self._update_model_install(job_id, phase="configure", progress_percent=95, progress="Enabling the verified video model and related capabilities in Tara…")
            capabilities = self.settings.data.setdefault("model_capabilities", {})
            capabilities.update(video_generation=model_id, video_upscaling=model_id, video_section_update=model_id)
            if installed.get("text_encoder_available"):
                capabilities["video_text_encoder"] = "ltx25_gemma4" if model_id == "ltx25_mlx_q8" else "gemma3_12b_it_4bit"
            self.settings.save()
            with self.lock:
                self.model_install_jobs[job_id].update(status="complete", phase="ready", progress_percent=100, progress="Model downloaded, verified, configured, and ready for video generation without restarting.")
                self._persist_model_install_jobs()
        except Exception as exc:
            with self.lock:
                if job_id in self.model_install_jobs:
                    current = self.model_install_jobs[job_id]
                    if current.get("status") == "cancelling":
                        current.update(status="cancelled", progress="Download cancelled. Partial files can resume on the next attempt.")
                    else:
                        current.update(status="failed", progress=str(exc)[-800:])
                    self._persist_model_install_jobs()
        finally:
            with self.lock:
                self._model_install_processes.pop(job_id, None)

    def model_install_job(self, job_id: str) -> dict:
        with self.lock:
            job = self.model_install_jobs.get(job_id)
            if not job:
                raise ValueError("That model setup job was not found.")
            return {key: value for key, value in job.items() if key not in {"target", "retry_payload"}}

    def resume_model_install(self, job_id: str, host_ticket: str | None = None) -> dict:
        with self.lock:
            job = self.model_install_jobs.get(job_id)
            if not job or job.get("status") not in {"interrupted", "failed", "cancelled"}:
                raise ValueError("This model download cannot be resumed.")
            payload = job.get("retry_payload")
        if not isinstance(payload, dict):
            raise ValueError("This download has no saved resume information.")
        model_name = str(job.get("model_name") or "")
        catalog = svc.model_setup_catalog(self.settings.data)
        if any(job.get("model_id") == f"ollama:{item['id']}" and item.get("gguf")
               for item in catalog.get("text_models", [])):
            raise ValueError("This old Ollama pull cannot resume. Download the model from Recommended chat models using llama.cpp.")
        if job.get("kind") == "ollama_pull" and model_name in svc.available_ollama_models(self.settings):
            resumed_id = host_jobs.create("model", host_ticket)
            self.settings.data["model"] = model_name
            self.settings.data.setdefault("model_capabilities", {})["text_generation"] = f"ollama:{model_name}"
            self._adapt_context_window_to_active_model()
            self.settings.save()
            self.activate_model_runtime()
            with self.lock:
                job = {**job, "job_id": resumed_id, "status": "complete", "phase": "ready", "progress_percent": 100, "progress": "Model was already complete; Tara configured it for chat without restarting."}
                self.model_install_jobs[resumed_id] = job
                self._persist_model_install_jobs()
            return {key: value for key, value in job.items() if key not in {"target", "retry_payload"}}
        return self.start_model_install({**payload, "_host_ticket": host_ticket})

    def start_model_uninstall(self, data: dict) -> dict:
        name = str((data or {}).get("model_name") or "").strip()
        installed = svc.available_ollama_models(self.settings)
        if not name or name not in installed:
            raise ValueError("Choose an installed Ollama model to remove.")
        model_ref = f"ollama:{name}"
        configured = [self.settings.model]
        configured.extend(str(value) for value in (self.settings.data.get("model_capabilities") or {}).values())
        if name in configured or model_ref in configured:
            raise ValueError("This model is assigned to an active Tara capability. Select another model first, then remove it.")
        running = self._running_ollama_models()
        if running is None:
            raise ValueError("Tara could not verify whether Ollama is using this model. Check that Ollama is running, then try again.")
        if name in running:
            raise ValueError("Ollama is currently using this model. Wait until it is unloaded, then try removal again.")
        ollama = svc.ollama_for(self.settings).executable
        if not ollama:
            raise ValueError("Tara could not locate the Ollama command-line tool.")
        job_id = host_jobs.create("model", data.get("_host_ticket"))
        job = {"job_id": job_id, "model_id": model_ref, "model_name": name, "kind": "ollama_uninstall", "status": "queued", "phase": "preflight", "progress_percent": 2, "progress": "Checking that Tara and Ollama are not using this model…"}
        with self.lock:
            if any(item.get("status") in {"queued", "running", "cancelling"} for item in self.model_install_jobs.values()):
                raise ValueError("A model operation is already in progress.")
            self.model_install_jobs[job_id] = job
            self._persist_model_install_jobs()
        svc.threading.Thread(target=self._run_ollama_model_uninstall, args=(job_id, ollama, name), daemon=True).start()
        return dict(job)

    def _running_ollama_models(self) -> set[str] | None:
        return svc.ollama_for(self.settings).running_models()

    def _run_ollama_model_uninstall(self, job_id: str, ollama: svc.Path | str | None, model_name: str) -> None:
        try:
            provider = svc.OllamaProvider(self.settings.ollama_host, executable=ollama) if ollama else self.model_provider
            running = self._running_ollama_models()
            if running is None:
                raise RuntimeError("Tara could not verify that Ollama is not using this model. Keep the model installed and try again when Ollama is reachable.")
            if model_name in running:
                raise RuntimeError("Ollama began using this model before removal started. Wait until it is unloaded, then try again.")
            def progress(message: str) -> None:
                with self.lock:
                    if job_id in self.model_install_jobs:
                        job = self.model_install_jobs[job_id]
                        job.update(status="running", phase="download", progress_percent=15,
                                   progress=(message[-400:] or f"Removing {model_name} and its local model files…"))
                        self._persist_model_install_jobs()
            def track_process(process: svc.subprocess.Popen | None) -> None:
                with self.lock:
                    if process is None:
                        self._model_install_processes.pop(job_id, None)
                    else:
                        self._model_install_processes[job_id] = process
            provider.remove(model_name, on_progress=progress, on_process=track_process)
            with self.lock:
                self.model_install_jobs[job_id].update(phase="verify", progress_percent=88, progress="Verifying that the model was removed from Ollama…")
                self._persist_model_install_jobs()
            if model_name in svc.available_ollama_models(self.settings):
                raise RuntimeError("Ollama reported success, but the model is still present in its installed model list.")
            if self.settings.data.get("model_default") == model_name:
                self.settings.data["model_default"] = self.settings.model
                self.settings.save()
            with self.lock:
                self.model_install_jobs[job_id].update(status="complete", phase="ready", progress_percent=100, progress="Model removed from Ollama and its local files were deleted.")
                self._persist_model_install_jobs()
        except Exception as exc:
            with self.lock:
                if job_id in self.model_install_jobs:
                    self.model_install_jobs[job_id].update(status="failed", progress=str(exc)[-800:])
                    self._persist_model_install_jobs()
        finally:
            with self.lock:
                self._model_install_processes.pop(job_id, None)

    def cancel_model_install(self, job_id: str) -> dict:
        with self.lock:
            job = self.model_install_jobs.get(job_id)
            process = self._model_install_processes.get(job_id)
            if not job or job.get("status") not in {"queued", "running"}:
                raise ValueError("That model download is no longer active.")
            host_jobs.cancel(job_id)
            job.update(status="cancelling", progress="Stopping the model download. Partial files will remain resumable.")
            self._persist_model_install_jobs()
            if process and process.poll() is None:
                self._terminate_model_process(process)
            return {"job_id": job_id, "status": job["status"]}
