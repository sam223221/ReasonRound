import { lazy, useEffect, useState } from "react";
import { Lazy } from "./components/lazy";
import { ErrorState, Loading } from "./components/ui";
import { api, ApiError, onUnauthorized } from "./lib/api";
import { navigate, useLocation } from "./lib/router";
import type { Me, TeacherMe } from "./lib/types";
import { Join } from "./pages/student/Join";
import { Login } from "./pages/teacher/Login";

// Everything after the join and login screens loads on demand, so those two stay light.
const StudentApp = lazy(() => import("./pages/student/StudentApp").then((m) => ({ default: m.StudentApp })));
const Projector = lazy(() => import("./pages/teacher/Projector").then((m) => ({ default: m.Projector })));
const TeacherApp = lazy(() => import("./pages/teacher/TeacherApp").then((m) => ({ default: m.TeacherApp })));

const SESSION_ENDED = "This session has ended.";

/** `/teach*` and `/projector` belong to the teacher; every other path is the student's. */
export function App() {
  const { path, query } = useLocation();
  if (path === "/projector" || path.startsWith("/teach")) return <TeacherArea path={path} />;
  return <StudentArea code={query.get("code") ?? ""} />;
}

function StudentArea({ code }: { code: string }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [notice, setNotice] = useState<string | null>(null);
  const [bootError, setBootError] = useState<string | null>(null);

  const boot = () => {
    setBootError(null);
    api<Me>("/api/me")
      .then(setMe)
      .catch((e: ApiError) => (e.status === 401 ? setMe(null) : setBootError(e.message)));
  };
  useEffect(boot, []);
  // Any 401 means this browser is no longer in a session: back to the join screen,
  // saying why only when the teacher closed it.
  useEffect(
    () =>
      onUnauthorized((message) => {
        setMe(null);
        setNotice(message === SESSION_ENDED ? message : null);
      }),
    [],
  );

  if (bootError) return <ErrorState message={bootError} onRetry={boot} />;
  if (me === undefined) return <Loading />;
  if (me === null)
    return (
      <Join
        initialCode={code}
        notice={notice}
        onJoined={(joined) => {
          setNotice(null);
          setMe(joined);
          if (code) navigate("/", true);
        }}
      />
    );
  return (
    <Lazy>
      <StudentApp me={me} onMe={setMe} />
    </Lazy>
  );
}

function TeacherArea({ path }: { path: string }) {
  const [teacher, setTeacher] = useState<TeacherMe | null | undefined>(undefined);
  const [bootError, setBootError] = useState<string | null>(null);

  const boot = () => {
    setBootError(null);
    api<TeacherMe>("/api/teacher/me")
      .then(setTeacher)
      .catch((e: ApiError) => (e.status === 401 ? setTeacher(null) : setBootError(e.message)));
  };
  useEffect(boot, []);
  useEffect(() => onUnauthorized(() => setTeacher(null)), []);

  if (bootError) return <ErrorState message={bootError} onRetry={boot} />;
  if (teacher === undefined) return <Loading />;
  if (teacher === null) return <Login onLogin={boot} />;
  if (path === "/projector")
    return (
      <Lazy>
        <Projector />
      </Lazy>
    );

  const logout = async () => {
    await api("/api/teacher/logout", { method: "POST" }).catch(() => undefined);
    setTeacher(null);
  };
  return (
    <Lazy>
      <TeacherApp path={path} onLogout={logout} />
    </Lazy>
  );
}
