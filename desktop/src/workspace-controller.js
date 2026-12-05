import { parseSharedWorkspace, parseWorkspaceLink } from "./workspace-directory.js";

const inputError = (message) => Object.assign(new Error(message), { userMessage: message });

/**
 * What failed, in the person's words. `stage` names the step a connection was in: "attach" (the app and this
 * computer's service), "probe" (the workspace's status check) or "load" (its page in the window). An error that knows
 * its own step says so in `error.stage`.
 */
export function workspaceProblem(error, stage = "probe") {
  const code = error?.cause?.code ?? error?.code ?? "";
  if (/CERT|TLS|SSL/.test(code)) return "Secure connection unavailable. Ask the host to check the workspace’s HTTPS certificate.";
  if (["ENETUNREACH", "EHOSTUNREACH"].includes(code)) return "You’re offline. Connect to your network, then try again.";
  if (error?.message === "Heinzelmännchen could not find its installed local service.") return "Reinstall the local service, then select This Mac.";
  if (error?.message?.startsWith("This hz is too old for the app.")) return "Update the local service with hz system update, then select This Mac.";
  const step = error?.stage ?? stage;
  if (step === "attach") return "The app could not attach to the local service. Run hz ui status on this computer, then try again.";
  if (error?.name === "TimeoutError") return step === "load"
    ? "Still trying to connect: the workspace answers, but its window did not finish loading. Try again."
    : "Still trying to connect: the workspace did not answer its status check. Check that the host is awake, then try again.";
  if (error?.status === 401) return "Sign-in required. Ask the host for a fresh private sign-in link.";
  if (error?.status === 403) return "This workspace denied access. Check your access to the host’s private network.";
  if (error?.status === 404 || error?.status === 410) return "No Heinzel workspace at this address. Ask the host to share it again.";
  if (step === "load") return "The workspace answers, but its window could not load it. Try again.";
  return "Workspace out of reach. Check the host, network and HTTPS certificate, then try again.";
}

/** The message for a failed app start: before the local service attached, or after it while its window opened. */
export function startupProblem(error, attached) {
  if (error?.message?.includes("too old")) return error.message;
  if (attached) return workspaceProblem(error, "load");
  return error?.message?.includes("too long")
    ? "The local service did not become ready within 30 seconds. Check that the installed hz command works, then try again."
    : "The local service could not start. Check that Heinzelmännchen is installed and try again.";
}

/** Serialize transitions; verification finishes before a working renderer is removed. */
export function createWorkspaceController({ directory, local, verify, replace, changed, current, hold = () => {}, selected = () => {} }) {
  let revision = 0;
  let pending = null;
  let busy = false;
  let message = "";
  let problem = false;
  let retry = null;
  let needsSignIn = false;
  let sharedOrigin = null, signInOrigin = null;
  const state = () => ({ busy, message, problem, needsSignIn, signInOrigin, current: current(), recent: directory.list(), canRetry: retry !== null });
  function linkTarget(link) {
    let target;
    try { target = parseWorkspaceLink(link); }
    catch (error) {
      try { sharedOrigin = parseSharedWorkspace(link); }
      catch {
        try { sharedOrigin = parseWorkspaceLink(link, { requireToken: false }).origin; }
        catch { throw inputError(error.message); }
      }
      throw Object.assign(inputError(`Workspace ${sharedOrigin}. Paste its private sign-in link to continue.`), { status: 401 });
    }
    if (sharedOrigin && target.origin !== sharedOrigin)
      throw Object.assign(inputError(`Use a sign-in link for ${sharedOrigin}, or enter another shared workspace link.`), { status: 401 });
    sharedOrigin = null;
    return target;
  }
  function resolveTarget(request) {
    if (request.kind === "local") { sharedOrigin = null; return local(); }
    if (request.kind === "recent") {
      sharedOrigin = null;
      const target = request.origin === current() ? { origin: request.origin } : directory.connection(request.origin);
      if (!target && directory.hasCredential?.(request.origin)) throw inputError("Saved sign-in is unavailable. Unlock your credentials and try again.");
      if (!target) throw Object.assign(inputError("Sign-in required. Paste a fresh private sign-in link below."), { status: 401 });
      return target;
    }
    if (request.kind === "link") {
      if (request.origin) sharedOrigin = request.origin;
      return linkTarget(request.link);
    }
    throw inputError("Choose a workspace to continue.");
  }
  async function connect(request, force = false) {
    if (busy && pending?.kind === request.kind && pending.origin === request.origin && pending.link === request.link) return state();
    pending = request;
    const ticket = ++revision;
    const valid = () => ticket === revision;
    hold(true);
    const recovering = retry?.origin === current();
    busy = true;
    problem = false;
    needsSignIn = false; signInOrigin = null;
    retry = null;
    message = request.kind === "local" ? "Starting the local workspace…" : "Checking workspace connection…";
    changed(state());
    let stage = request.kind === "local" ? "attach" : "probe";
    try {
      const target = request.kind === "local" ? await resolveTarget(request) : resolveTarget(request);
      stage = "probe";
      if (!valid()) return state();
      if (!force && !recovering && request.kind !== "link" && target.origin === current()) {
        message = "Connected";
      } else {
        retry = target;
        const facts = await verify(target);
        if (!valid()) return state();
        stage = "load";
        await replace(target, valid);
        if (!valid()) return state();
        selected(target, facts);
        const saved = !target.remote || directory.remember(target, facts?.version);
        message = saved ? "Connected" : "Connected. Sign-in is saved for this session only.";
        retry = null;
      }
    } catch (error) {
      if (!valid()) return state();
      problem = true; needsSignIn = error?.status === 401;
      if (needsSignIn) {
        signInOrigin = request.kind === "recent" ? request.origin : sharedOrigin ?? request.origin;
        retry = null;
      }
      message = error?.userMessage ?? workspaceProblem(error, stage);
    }
    finally { if (valid()) { busy = false; pending = null; hold(false); changed(state()); } }
    return state();
  }
  return {
    state,
    connect,
    cancel() {
      revision++; busy = false; pending = null; retry = null; needsSignIn = problem = false;
      sharedOrigin = signInOrigin = null; message = ""; hold(false); changed(state());
    },
    failed(target, error) { retry = target; problem = true; message = error.userMessage ?? workspaceProblem(error); changed(state()); },
    async inspect(target) {
      if (!target || busy) return state();
      const ticket = ++revision;
      busy = true; problem = false; needsSignIn = false; message = "Checking connection…"; changed(state());
      try {
        await verify(target);
        if (ticket !== revision) return state();
        if (retry?.origin === target.origin) message = "Connection restored. Try again to reopen the workspace.";
        else { retry = null; message = "Connected"; }
      }
      catch (error) { if (ticket !== revision) return state(); needsSignIn = error?.status === 401; retry = needsSignIn ? null : target; problem = true; message = workspaceProblem(error); }
      finally { if (ticket === revision) { busy = false; changed(state()); } }
      return state();
    },
    async retry() {
      if (!retry || busy) return state();
      const target = retry;
      return connect(target.remote ? { kind: "link", link: `${target.origin}/#token=${target.token}` } : { kind: "local" }, true);
    },
    forget(origin) {
      if (!busy) {
        if (retry?.origin === origin) retry = null;
        problem = !directory.forget(origin);
        message = problem ? "Could not save this change. Try again." : "Workspace forgotten";
        changed(state());
      }
      return state();
    },
  };
}

/** An exact bundled main document, never a workspace renderer or an embedded frame. */
export function isPickerFrame(event, picker, pickerURL) {
  try {
    return Boolean(picker && !picker.isDestroyed() && event.sender === picker.webContents &&
      !event.sender.isDestroyed() && event.senderFrame === event.sender.mainFrame &&
      !event.senderFrame.isDestroyed() && !event.senderFrame.detached && event.senderFrame.url === pickerURL);
  } catch { return false; }
}
