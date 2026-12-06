# Video workflow tests

The focused video backend modules are `tara.video` (model registry, project persistence, and path validation), `tara.video_review` (frame scoring and best-region stitching), and `tara.model_discovery` (monthly model candidate catalog). They are covered separately from Tara's much broader chat/voice service. The frontend controller is isolated in `tara/web/video-projects.js` so Node can execute the video project interaction flows without Tara, macOS voices, network services, or a browser install.

Install the development dependency with:

```sh
.venv/bin/pip install -r requirements-dev.txt
```

Run backend coverage:

```sh
.venv/bin/python -m coverage run --branch --source=tara.video,tara.video_review,tara.model_discovery -m unittest tests.test_video_backend tests.test_video_review tests.test_model_discovery
.venv/bin/python -m coverage report -m
```

The Phase 18 focused run measured 97% combined coverage for these video backend modules. The whole-package run measured 51% at the 197-test checkpoint. For whole-project backend coverage, run:

```sh
.venv/bin/coverage erase
.venv/bin/coverage run --branch --source=tara -m unittest discover -s tests
.venv/bin/coverage report -m
```

Run service and local API integration cases:

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_video_service.py'
.venv/bin/python -m unittest discover -s tests -p 'test_video_api.py'
```

Run frontend tests and built-in JavaScript coverage:

```sh
node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs
```

The 95% target applies to these focused video backend modules and frontend controller, not all of Tara's existing chat, voice, desktop, and general-purpose tool code. Use `.venv/bin/coverage run --branch --source=tara -m unittest discover -s tests` for an honest package-wide report; coverage gaps outside the video feature remain tracked separately.
