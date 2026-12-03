# AgriVision AI — Audit and Engineering Roadmap

**Audit date:** 2026-11-22; updated 2026-11-30  
**Current state:** Phases 1–3 are complete. A trained PlantDoc model is available and connected to the existing image-analysis control; full scanner workflow and prediction history are still pending. The user has approved continuing development.

## 1. Existing project inventory

The workspace contains approximately 34 project files, plus a local virtual environment and runtime data:

| Area | Existing files and contents |
|---|---|
| Backend | `backend/main.py` (FastAPI routes); `backend/auth.py` (password hashing, signed bearer tokens and device key); `backend/create_admin.py` (first-admin bootstrap); `backend/db.py` (SQLite setup); `backend/ai_engine.py` (optional YOLO inference); `backend/training.py` (background-thread training); `backend/__init__.py` |
| Frontend | `web/index.html`, `web/style.css`, `web/app.js`; Arabic RTL dashboard with image library, categories, telemetry, training and event-log views |
| Database and local data | `data/agrivision.db`, `data/.gitkeep`, `uploads/.gitkeep`, one JPG in `uploads/`; versioned schema migrations preserve the six core tables and add dataset, training, model, prediction, knowledge, device and settings tables |
| AI and datasets | YOLO starter template in `datasets/plant-disease/`; converted public PlantDoc data in `datasets/plant_disease_plantdoc/`; active model at `models/best.pt` and continued-training artifacts under `runs/detect/plantdoc-30-continuation/` |
| Hardware | `hardware/esp32_agri_node/esp32_agri_node.ino` and Arabic setup instructions; ESP32 sends sensor readings over HTTP |
| Native | C image-buffer utility, optional OpenCV C++ probe, `native/CMakeLists.txt`, and `native/build_native.bat` |
| Tests | `tests/test_backend.py`, `tests/conftest.py`; eight backend/API tests |
| Configuration and documentation | `.env.example`, `.gitignore`, `README.md`, `docs/API_AR.md`, `PROGRESS.md`, `run.bat`, core/dev/AI requirements files |

### Existing API surface

Health and login/current-user; admin user list/create/update; statistics; category list/create/delete; image list/upload/read-protected-file/annotation/delete; bounding-box read/write; YOLO ZIP export; prediction and local model listing; training start/status; device-token telemetry receive; user-authenticated simulation/latest readings; and admin event-log listing. FastAPI's generated OpenAPI page is available through the framework defaults.

## 2. Findings and gaps

### Security status and remaining limits

- Backend Bearer authentication, viewer/annotator/admin authorization, salted PBKDF2 password hashes and device-token validation are implemented. `run.bat` now binds to `127.0.0.1`.
- The web frontend now has a minimal login/logout flow and sends bearer tokens, including on protected image loads. Full role-aware UI behavior and the remaining product pages are still pending Phase 4. Do not expose the API to a network until deployment configuration is deliberately reviewed.
- Production hardening remains: HTTPS, login rate limiting, secret rotation policy, deployment/network configuration and security-focused review.
- ESP32 firmware does not yet send the required `X-Device-Token` header. The API's real-device ingestion therefore awaits the IoT firmware integration in Phase 12; credentials, address and calibration are still placeholders.

### Functional and data gaps

- The interface currently contains six views, not the full set of requested product pages. Several requested areas (users, reports, disease/pest/treatment library, settings, device management and model management) do not exist yet.
- SQLite initialization applies versioned, transactional migrations and preserves legacy rows. Dataset/model/job/prediction/knowledge/device/settings tables now exist, but product APIs and UI for managing most of these records remain pending.
- The annotation API stores normalized boxes and the UI can draw, select, reclassify and delete them. The editor does not implement resizing or moving existing boxes.
- Dataset export creates only train/val splits and exports annotated images. There is no quality scanner, test split, duplicate detection, class-balance report or quality gate before training.
- A 29-class public PlantDoc dataset has been converted into train/val/test YOLO splits and used to train a model. It is not Algeria-specific or validated as a diagnostic model. The continued 30-epoch run scored mAP50=0.599 and mAP50-95=0.464 on test; the existing active model remains selected because its recorded test scores were slightly higher. The separate local starter template still has no images or labels. `/api/models` lists local `.pt` files but does not validate or register versions.
- Training runs in a background thread, but has no cancellation, persisted job history, live metrics/progress, model registry, or GPU/CPU selection interface. Its YAML validation checks paths and basic structure, not dataset/label quality.
- Sensor simulation is implemented, but no physical ESP32 or sensors were available for verification. The project does not yet manage registered devices, thresholds, or alerts.
- The C/C++ utilities have no tests or Python integration. The native build attempt failed because `cmake` is not available in the current PATH. Also review `build_native.bat`'s error-handling line before relying on its configure/build sequence.
- `run.bat` installs/upgrades dependencies on each launch. `.env.example` now documents auth/device settings, but there is no dedicated `setup.bat`.
- Standalone model-training and hardware guides remain incomplete; the current API surface is documented in `docs/API_AR.md`.

### Code-review observations to address in the relevant phases

- Inference now lazily reuses the loaded YOLO model, logs supported inference failures and reports the limits of the PlantDoc detector. Model version selection and persistent prediction history remain future work.
- Frontend refresh/telemetry/training-status failures are logged to the browser console in some paths rather than shown as actionable UI errors.
- The web UI still labels the local account `ADMIN`, but the UI has not yet been connected to the new login and role APIs.
- C buffer-size multiplication has no explicit overflow check; add focused native boundary tests before using it with untrusted dimensions.

These are source-level findings, not a penetration test, hardware certification, or validation of a trained model.

## 3. Ordered implementation plan

Each phase is sequential. Do not start a later phase until the current phase's acceptance checks pass and the user approves continuing.

| Phase | Scope | Completion gate |
|---|---|---|
| 1. Project analysis and structure | Inventory the existing code, runtime assets, tests and docs; identify gaps; maintain this roadmap and progress log. | Audit documented; current tests and limitations recorded. **Complete.** |
| 2. Backend | Organize FastAPI services and schemas; add validation, explicit errors, upload controls, authentication/RBAC foundations, and the requested API domains using existing patterns. | Endpoint/API tests cover authorized and unauthorized access, validation and failure paths. **Complete for the current backend foundation.** |
| 3. Database | Introduce versioned migrations and relational schema for users/roles, plants/categories, images/annotations, datasets/versions, jobs, models/predictions, knowledge, sensors/readings, logs and settings. | Migration from the current SQLite database preserves existing users, images, categories, annotations, events and readings; database tests pass. **Complete.** |
| 4. User interface | Incrementally connect responsive RTL pages and real API states; implement accessible loading, empty and error states, and theme controls. | Every delivered control is connected to a tested backend action; browser integration checks pass. |
| 5. Plant scanner | Add camera/file capture, preview and persisted prediction records; distinguish model-backed, simulated and unavailable results. | Tests prove no unsupported diagnosis/confidence is shown when a valid model is absent. |
| 6. Image annotation | Complete box editing (draw, select, move, resize, class management) and YOLO import/export, including train/valid/test and validated `data.yaml`. | Annotation and round-trip format tests pass. |
| 7. Dataset quality | Check image integrity, missing/invalid labels, box bounds, duplicates, splits and class balance; block training on critical errors. | Quality-report tests cover critical errors and valid datasets; training gate is enforced. |
| 8. AI training | Add validated background jobs, safe stop, persisted progress/metrics/checkpoints and CPU/GPU selection; train only on user-supplied data. | Worker tests pass; an actual training run is separately documented only when data, weights and compute are available. |
| 9. Model manager | Register model versions, validate/test artifacts, select active model, compare metrics and archive prior versions. | Model lifecycle and inference tests pass using a real test model when available. |
| 10. Plant intelligence | Add sourced plant/disease/pest/treatment records and clearly distinguish verified references from uncertain suggestions. | Content provenance and API/UI tests pass; no unsupported treatment advice is presented as fact. |
| 11. Hybrid AI | Add explicit local/optional-online/hybrid selection and consent before any image leaves the device; handle offline and missing-model states. | Tests verify consent, data routing and unavailable/offline behavior. |
| 12. IoT and ESP32 | Add device registration, authenticated telemetry, simulation, limits/alerts and dashboard history; document hardware setup. | API/simulation tests pass; real hardware is marked untested until physically exercised. Do not add actuator control without independent safeguards. |
| 13. Native components | Fix build-script reliability, test C boundary cases, and keep native dependencies only where useful. | CMake configure/build and native tests pass in a toolchain-equipped environment. |
| 14. Reports | Add diagnosis, dataset, training, model, sensor and activity exports in supported formats. | Export schema/content tests pass. |
| 15. Security hardening | Review authentication/authorization, upload/storage boundaries, secrets, network exposure, audit logging and dependency/configuration risks. | Security-focused tests and a documented review pass; no public exposure before this gate. |
| 16. Test suite | Expand unit, API, database, upload, annotation, dataset, training, inference and frontend integration coverage. | Required suite passes; unavailable hardware/model tests remain explicitly identified rather than represented as passing. |
| 17. Windows run and distribution | Add reliable setup/run scripts, environment example, complete user/API/hardware/training guides and supported startup behavior. | Fresh Windows setup and launch are verified from documented steps. |

## 4. Current verification and constraints

- `.venv\Scripts\python.exe -m pytest -q`: **18 passed**, with one Starlette/httpx deprecation warning.
- `.venv\Scripts\python.exe -m compileall -q backend tests`: passed.
- `.venv\Scripts\python.exe -m pip check`: no broken requirements.
- Pylance workspace diagnostics: no new issues; the optional `ultralytics` import remains unresolved because AI extras are not installed.
- `native/build_native.bat`: could not proceed because `cmake` is not recognized in the current environment.
- No real YOLO training/inference, physical sensor/ESP32 test, browser authentication integration/compatibility test, or native compilation was performed.

## 5. Next action

Proceed with Phase 4: complete role-aware responsive UI states and integrate the new database-backed features incrementally. Phase 5 still needs persisted prediction records and a complete capture/preview flow; nutrient deficiency diagnosis requires a separate, validated dataset and model.
