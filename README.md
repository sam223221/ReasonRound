# ReasonRound

ReasonRound is a classroom tool for programming lectures. The lecturer can pause a C# example, ask the room to suggest the next line, and bring a response back into the shared program. Students can also explain a multiple-choice selection, write an open answer or request help with a passage of code.

This is the public source snapshot for Sam Gleðisheygg's Software Engineering bachelor project at the University of Southern Denmark, Sønderborg. The application uses its original name, **AITA** (AI Teaching Assistant). This is a student project. The [brand notes](frontend/public/brand/README.md) describe the SDU assets.

## Try it locally

Use Python 3.11 or later, Node.js 22.12 or later, npm and Bash. For executable C# exercises, start Docker and pull the SDK image. PowerPoint conversion also needs LibreOffice.

Run these commands in Bash from the repository root.

~~~bash
./scripts/setup.sh
docker pull mcr.microsoft.com/dotnet/sdk:10.0
read -r -s -p "Choose a local teacher password: " LEAGUE_TEACHER_PASSWORD
echo
export LEAGUE_TEACHER_PASSWORD
AI_PROVIDER=offline LEAGUE_RUNNER=docker ./scripts/dev.sh
~~~

1. Open [the lecturer view](http://127.0.0.1:5173/teach) and sign in with the password you chose. Login is disabled if the password is missing or blank.
2. Start a session with the built-in interfaces lesson and open [the projector](http://127.0.0.1:5173/projector) in the same browser.
3. Open [the student view](http://127.0.0.1:5173/) in a separate browser profile and enter the join code. Use fictional answers for testing.

The offline configuration runs without an AI key. Online providers may receive submitted content. Keep credentials in the server environment and use synthetic examples when testing.

## Source guide

| Area | Implementation |
| --- | --- |
| Session state and access | [Sessions](backend/sessions.py), [authentication](backend/auth.py), [SQLite storage](backend/db.py) |
| Live coding and presentation | [Questions and responses](backend/livecoding.py), [drawing relay](backend/live.py), [slides](backend/slides.py) |
| Feedback | [Exercise handling](backend/tasks.py), [reasoning and retries](backend/reasoning.py), [open answers](backend/feedback.py) |
| Browser views | [Student](frontend/src/pages/student), [lecturer and projector](frontend/src/pages/teacher) |
| Verification | [Backend tests](backend/tests), [browser tests](frontend/tests), [class simulator](scripts/simulate_class.py) |

## Checks

~~~bash
.venv/bin/python -m pytest backend/tests -q
RUN_CODE_TESTS=1 LEAGUE_RUNNER=docker .venv/bin/python -m pytest backend/tests -q
npm --prefix frontend run build
~~~

The browser tests use Chrome and a separate local test server with a temporary database and test-only sign-in. Run them with `npm --prefix frontend run test:e2e` after setup.

## Deployment

The Compose configuration is for a trusted local demo. It runs C# in the application container, where code can access the application environment and database. For untrusted code, use the host setup above with the per-run Docker runner. Review access controls, provider configuration, retention and consent before classroom use. The activity-sharing switch does not prevent storage of submitted work.

## Scope of this release

The development history, thesis, classroom records, evaluation datasets, logs and recordings remain outside this public repository. The evaluation scripts accept separately supplied inputs. This snapshot removes the original teacher password fallback and uses separate test credentials.
