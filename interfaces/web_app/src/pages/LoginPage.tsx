import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  Activity,
  CheckCircle2,
  Eye,
  EyeOff,
  GitBranch,
  KeyRound,
  Layers,
  Lock,
  Mail,
  ShieldCheck,
} from "lucide-react";
import QRCode from "qrcode";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useLocation, useNavigate } from "react-router";
import { z } from "zod";
import { useAuth } from "@/auth/AuthProvider";
import { BrandMark } from "@/components/Brand";
import { Button, Checkbox, Dialog, Field, Input, Notice } from "@/components/ui";
import { api, ApiError, setCsrfToken } from "@/lib/api";
import { DEMO_EMAIL, DEMO_PASSWORD } from "@/lib/demoAdapter";
import { keys } from "@/lib/queries";
import { LoginSchema, type Stage } from "@/lib/schemas";

function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.status === 401 && err.detail ? err.detail : err.userMessage;
  return "Something went wrong. Please try again.";
}

const FEATURES = [
  { icon: <Layers size={16} />, label: "Automated Retinal Layer Segmentation" },
  { icon: <Activity size={16} />, label: "Uncertainty-Aware Review" },
  { icon: <CheckCircle2 size={16} />, label: "Expert Annotation & Learning" },
  { icon: <GitBranch size={16} />, label: "Model Governance & Traceability" },
];

export function LoginPage() {
  const { me, refresh } = useAuth();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  const signedOut = (location.state as { signedOut?: boolean } | null)?.signedOut;
  const stage: Stage | "credentials" = me ? me.stage : "credentials";

  if (me?.stage === "full") return <Navigate to={from} replace />;

  const advance = async (next: Stage, csrf: string) => {
    setCsrfToken(csrf);
    await qc.invalidateQueries({ queryKey: keys.me });
    await refresh();
    if (next === "full") navigate(from, { replace: true });
  };

  return (
    <div className="dicnn-login-bg relative flex min-h-screen w-full items-center justify-center overflow-hidden p-4 sm:p-8 lg:p-12">
      {/* Ambient subtle retinal glow orb */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 left-[18%] h-80 w-80 rounded-full opacity-55 blur-3xl"
        style={{ background: "radial-gradient(circle, rgba(251,146,60,0.45) 0%, rgba(168,85,247,0.38) 45%, transparent 72%)" }}
      />

      <div className="relative z-10 grid w-full max-w-[1120px] items-center gap-10 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,440px)] lg:gap-14">
        {/* Left Branding Hero */}
        <motion.aside
          initial={{ opacity: 0, x: -16 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
          className="flex flex-col justify-between text-white"
        >
          <div>
            <div className="flex items-center gap-3">
              <BrandMark size={40} />
              <span className="text-2xl font-bold tracking-tight text-white">DICNN</span>
            </div>

            <h1 className="mt-8 text-3xl font-bold tracking-tight text-white sm:text-4xl">Dynamic Interactive CNN</h1>
            <p className="mt-2.5 text-base text-[#C2C3E4]">AI-Powered Retinal Layer Segmentation for OCT</p>

            <ul className="mt-8 flex flex-col gap-3.5">
              {FEATURES.map((f, idx) => (
                <motion.li
                  key={f.label}
                  initial={{ opacity: 0, x: -10 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ duration: 0.25, delay: 0.08 + idx * 0.05 }}
                  className="flex items-center gap-3.5 text-sm font-medium text-[#E4E5FA]"
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-white/15 bg-white/[0.08] text-[#C4B5FD]">
                    {f.icon}
                  </span>
                  {f.label}
                </motion.li>
              ))}
            </ul>
          </div>

          <div className="mt-10 hidden lg:block">
            <RetinalWaveArt />
            <p className="mt-4 max-w-md text-xs leading-relaxed text-[#9C9DC4]">
              Research use only. Not for clinical diagnosis or treatment decisions. Uncertainty estimates represent model confidence, not clinical certainty.
            </p>
          </div>
        </motion.aside>

        {/* Right Authentication Card */}
        <motion.main
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.32, ease: [0.16, 1, 0.3, 1] }}
          className="w-full rounded-[22px] border border-white/15 bg-surface p-7 shadow-[0_24px_64px_-12px_rgba(8,9,28,0.65)] sm:p-9"
        >
          {signedOut && stage === "credentials" && (
            <Notice tone="success" className="mb-5">
              You have been securely signed out.
            </Notice>
          )}
          {stage === "credentials" && <CredentialsStep onDone={advance} />}
          {stage === "mfa_pending" && <MfaStep onDone={advance} />}
          {stage === "password_change" && <PasswordStep onDone={advance} />}
          {stage === "mfa_enroll" && <EnrolStep onDone={advance} />}
        </motion.main>
      </div>
    </div>
  );
}

type Done = (next: Stage, csrf: string) => Promise<void>;

const LoginFormSchema = z.object({
  username: z.string().trim().min(1, "Enter your email or username."),
  password: z.string().min(1, "Enter your password."),
  remember: z.boolean().optional(),
});
type LoginFormValues = z.infer<typeof LoginFormSchema>;

function CredentialsStep({ onDone }: { onDone: Done }) {
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [forgotOpen, setForgotOpen] = useState(false);
  const [ssoOpen, setSsoOpen] = useState(false);

  const savedUser = typeof window !== "undefined" ? window.localStorage.getItem("dicnn.remember.user") ?? "" : "";
  const {
    register,
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(LoginFormSchema),
    defaultValues: { username: savedUser, password: "", remember: !!savedUser },
  });

  const onSubmit = async (values: LoginFormValues) => {
    setError(null);
    try {
      const res = await api.post(
        "/auth/login",
        { username: values.username, password: values.password },
        { schema: LoginSchema, quietUnauthorized: true },
      );
      if (values.remember) window.localStorage.setItem("dicnn.remember.user", values.username);
      else window.localStorage.removeItem("dicnn.remember.user");
      setValue("password", "");
      await onDone(res.stage, res.csrf_token);
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <>
      <form onSubmit={handleSubmit(onSubmit)} className="flex flex-col gap-5" noValidate>
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-ink">Welcome to DICNN</h2>
          <p className="mt-1 text-sm text-muted">Sign in to your workspace</p>
        </div>

        {error && <Notice tone="danger">{error}</Notice>}

        <Field label="Email or username" htmlFor="username" error={errors.username?.message}>
          <div className="relative">
            <Mail size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint" />
            <Input
              id="username"
              autoComplete="username"
              autoFocus
              placeholder="clinician@institute.org or username"
              className="h-10 bg-porcelain pl-9"
              invalid={!!errors.username}
              {...register("username")}
            />
          </div>
        </Field>

        <Field label="Password" htmlFor="password" error={errors.password?.message}>
          <div className="relative">
            <Lock size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint" />
            <Input
              id="password"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              placeholder="Enter your password"
              className="h-10 bg-porcelain pr-10 pl-9"
              invalid={!!errors.password}
              {...register("password")}
            />
            <button
              type="button"
              aria-label={showPassword ? "Hide password" : "Show password"}
              onClick={() => setShowPassword((v) => !v)}
              className="absolute top-1/2 right-2.5 -translate-y-1/2 cursor-pointer rounded-md p-1 text-muted hover:text-ink"
            >
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </Field>

        <div className="flex items-center justify-between gap-2">
          <Checkbox label="Remember me" {...register("remember")} />
          <button
            type="button"
            onClick={() => setForgotOpen(true)}
            className="cursor-pointer text-xs font-semibold text-violet hover:text-violet-strong hover:underline"
          >
            Forgot password?
          </button>
        </div>

        <Button type="submit" variant="primary" size="lg" busy={isSubmitting} className="w-full">
          Sign In
        </Button>

        <div className="relative flex items-center py-0.5">
          <div className="flex-1 border-t border-line" />
          <span className="px-3 text-xs text-muted">or continue with</span>
          <div className="flex-1 border-t border-line" />
        </div>

        <Button type="button" variant="secondary" size="lg" icon={<KeyRound size={15} />} onClick={() => setSsoOpen(true)} className="w-full">
          Single Sign-On (SSO)
        </Button>

        <div className="rounded-xl border border-violet/20 bg-lavender/55 p-3.5 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-semibold text-ink">Demo Preview Account</span>
            <button
              type="button"
              onClick={() => {
                setValue("username", DEMO_EMAIL, { shouldValidate: true });
                setValue("password", DEMO_PASSWORD, { shouldValidate: true });
              }}
              className="cursor-pointer font-semibold text-violet hover:underline"
            >
              Fill credentials
            </button>
          </div>
          <p className="mt-1 font-mono text-[11px] text-ink-2">
            Email: <span className="select-all font-semibold text-ink">{DEMO_EMAIL}</span> · Password:{" "}
            <span className="select-all font-semibold text-ink">{DEMO_PASSWORD}</span>
          </p>
          <p className="mt-1 text-[11px] text-muted">Explores all 12 screens with clearly labelled illustrative sample data.</p>
        </div>
      </form>

      <Dialog open={forgotOpen} onClose={() => setForgotOpen(false)} title="Password recovery" width="sm" footer={<Button variant="primary" onClick={() => setForgotOpen(false)}>Understood</Button>}>
        <p className="text-sm text-ink-2">
          DICNN uses administrator-managed local credentials with full audit traceability. Contact your system administrator to issue a one-time temporary password, which you will replace upon your next sign-in.
        </p>
      </Dialog>

      <Dialog open={ssoOpen} onClose={() => setSsoOpen(false)} title="Enterprise Single Sign-On (SSO)" width="sm" footer={<Button variant="primary" onClick={() => setSsoOpen(false)}>Close</Button>}>
        <div className="flex flex-col gap-3 text-sm text-ink-2">
          <Notice tone="info" title="OIDC / SAML Identity Provider not configured">
            This deployment currently authenticates against the local DICNN FastAPI identity store with TOTP multi-factor authentication.
          </Notice>
          <p className="text-xs text-muted">
            To enable enterprise SSO, configure an identity provider gateway in your deployment reverse proxy or backend auth module.
          </p>
        </div>
      </Dialog>
    </>
  );
}

function CodeForm({
  title,
  description,
  onSubmit,
  submitLabel,
}: {
  title: string;
  description: string;
  onSubmit: (code: string) => Promise<void>;
  submitLabel: string;
}) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <form
      className="flex flex-col gap-5"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          await onSubmit(code);
        } catch (err) {
          setError(errorText(err));
          setCode("");
        } finally {
          setBusy(false);
        }
      }}
    >
      {title && (
        <div>
          <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-xl bg-lavender text-violet">
            <ShieldCheck size={20} />
          </div>
          <h2 className="text-xl font-bold text-ink">{title}</h2>
          <p className="mt-1 text-sm text-muted">{description}</p>
        </div>
      )}
      {error && <Notice tone="danger">{error}</Notice>}
      <Field label="Six-digit verification code" htmlFor="code">
        <Input
          id="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          autoFocus
          maxLength={6}
          pattern="[0-9]{6}"
          className="tabular h-11 bg-porcelain text-center text-lg font-semibold tracking-[0.35em]"
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
        />
      </Field>
      <Button type="submit" variant="primary" size="lg" busy={busy} disabled={code.length !== 6} className="w-full">
        {submitLabel}
      </Button>
    </form>
  );
}

function MfaStep({ onDone }: { onDone: Done }) {
  return (
    <CodeForm
      title="Two-factor verification"
      description="Open your authenticator app and enter the current 6-digit code for DICNN."
      submitLabel="Verify code"
      onSubmit={async (code) => {
        const res = await api.post<{ stage: Stage; csrf_token: string }>("/auth/mfa/verify", { code }, { quietUnauthorized: true });
        await onDone(res.stage, res.csrf_token);
      }}
    />
  );
}

function PasswordStep({ onDone }: { onDone: Done }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mismatch = repeat.length > 0 && next !== repeat;
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          const res = await api.post<{ stage: Stage; csrf_token: string }>("/auth/password", { current_password: current, new_password: next });
          await onDone(res.stage, res.csrf_token);
        } catch (err) {
          setError(errorText(err));
        } finally {
          setBusy(false);
        }
      }}
    >
      <div>
        <h2 className="text-xl font-bold text-ink">Choose a new password</h2>
        <p className="mt-1 text-sm text-muted">Your account has a temporary password. Replace it before continuing.</p>
      </div>
      {error && <Notice tone="danger">{error}</Notice>}
      <Field label="Temporary password" htmlFor="current">
        <Input id="current" type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      </Field>
      <Field label="New password" htmlFor="new" hint="At least 12 characters. Avoid your username and common phrases.">
        <Input id="new" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
      </Field>
      <Field label="Repeat new password" htmlFor="repeat" error={mismatch ? "The passwords do not match." : null}>
        <Input id="repeat" type="password" autoComplete="new-password" invalid={mismatch} value={repeat} onChange={(e) => setRepeat(e.target.value)} />
      </Field>
      <Button type="submit" variant="primary" size="lg" busy={busy} disabled={!current || next.length < 12 || next !== repeat} className="w-full">
        Save new password
      </Button>
    </form>
  );
}

export function EnrolStep({ onDone }: { onDone: Done }) {
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api
      .post<{ secret: string; otpauth_uri: string }>("/auth/mfa/setup")
      .then(async (s) => {
        setSetup(s);
        setQr(await QRCode.toDataURL(s.otpauth_uri, { margin: 1, width: 176, color: { dark: "#17172E", light: "#ffffff" } }));
      })
      .catch((err) => setError(errorText(err)));
  }, []);
  return (
    <div className="flex flex-col gap-5">
      <div>
        <h2 className="text-xl font-bold text-ink">Set up two-factor authentication</h2>
        <p className="mt-1 text-sm text-muted">Scan the QR code with your authenticator app, then enter the six-digit code it generates.</p>
      </div>
      {error && <Notice tone="danger">{error}</Notice>}
      {setup && (
        <div className="flex items-start gap-4 rounded-xl border border-line bg-porcelain p-3.5">
          {qr ? <img src={qr} alt="QR code for authenticator app" width={120} height={120} className="rounded-lg bg-white p-1" /> : <div className="h-[120px] w-[120px]" />}
          <div className="min-w-0 text-xs">
            <p className="font-medium text-muted">Manual setup key:</p>
            <p className="mt-1.5 rounded-md bg-surface p-2 font-mono text-[11px] break-all text-ink select-all">{setup.secret}</p>
          </div>
        </div>
      )}
      <CodeForm
        title=""
        description=""
        submitLabel="Enable two-factor authentication"
        onSubmit={async (code) => {
          const res = await api.post<{ stage: Stage; csrf_token: string }>("/auth/mfa/enable", { code });
          await onDone(res.stage, res.csrf_token);
        }}
      />
    </div>
  );
}

/** Luminous retinal OCT layer illustration inspired by the DICNN login screen. */
function RetinalWaveArt() {
  const curve = (offset: number, dip: number, amp = 0.04) => {
    const pts = Array.from({ length: 61 }, (_, i) => {
      const x = i / 60;
      const y = offset + amp * Math.sin(x * 4.2) + dip * Math.exp(-(((x - 0.56) / 0.13) ** 2));
      return `${(x * 600).toFixed(1)},${(y * 190).toFixed(1)}`;
    });
    return pts.join(" ");
  };

  return (
    <div className="relative overflow-hidden rounded-2xl border border-white/10 bg-[#0C0D26]/65 p-3 backdrop-blur-sm">
      <svg viewBox="0 0 600 190" className="h-36 w-full" aria-hidden="true">
        <defs>
          <radialGradient id="opticFlare" cx="72%" cy="46%" r="36%">
            <stop offset="0%" stopColor="#FDBA74" stopOpacity="0.9" />
            <stop offset="35%" stopColor="#EC4899" stopOpacity="0.45" />
            <stop offset="70%" stopColor="#7028E8" stopOpacity="0.18" />
            <stop offset="100%" stopColor="#0C0D26" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="layerCyan" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#818CF8" stopOpacity="0.2" />
            <stop offset="45%" stopColor="#38BDF8" stopOpacity="0.95" />
            <stop offset="80%" stopColor="#C084FC" stopOpacity="0.85" />
            <stop offset="100%" stopColor="#7028E8" stopOpacity="0.1" />
          </linearGradient>
          <linearGradient id="layerViolet" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#7028E8" stopOpacity="0.15" />
            <stop offset="50%" stopColor="#A855F7" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#EC4899" stopOpacity="0.2" />
          </linearGradient>
        </defs>
        <rect width="600" height="190" fill="url(#opticFlare)" />
        <motion.polyline
          initial={{ pathLength: 0, opacity: 0 }}
          animate={{ pathLength: 1, opacity: 1 }}
          transition={{ duration: 1.1, ease: "easeOut" }}
          points={curve(0.36, 0.24, 0.03)}
          fill="none"
          stroke="url(#layerCyan)"
          strokeWidth="2.4"
          strokeLinecap="round"
        />
        <motion.polyline
          initial={{ pathLength: 0, opacity: 0 }}
          animate={{ pathLength: 1, opacity: 1 }}
          transition={{ duration: 1.2, delay: 0.12, ease: "easeOut" }}
          points={curve(0.5, 0.16, 0.025)}
          fill="none"
          stroke="url(#layerViolet)"
          strokeWidth="2.8"
          strokeLinecap="round"
        />
        <motion.polyline
          initial={{ pathLength: 0, opacity: 0 }}
          animate={{ pathLength: 1, opacity: 1 }}
          transition={{ duration: 1.3, delay: 0.22, ease: "easeOut" }}
          points={curve(0.64, 0.08, 0.02)}
          fill="none"
          stroke="#C4B5FD"
          strokeWidth="1.6"
          strokeOpacity="0.7"
          strokeLinecap="round"
        />
        <motion.polyline
          initial={{ pathLength: 0, opacity: 0 }}
          animate={{ pathLength: 1, opacity: 1 }}
          transition={{ duration: 1.4, delay: 0.3, ease: "easeOut" }}
          points={curve(0.76, 0.03, 0.015)}
          fill="none"
          stroke="#8B5CF6"
          strokeWidth="1.3"
          strokeOpacity="0.5"
          strokeLinecap="round"
        />
      </svg>
    </div>
  );
}
