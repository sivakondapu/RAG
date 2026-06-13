import { useSignIn } from "@clerk/clerk-react";
import { useState } from "react";

type Step = "email" | "password" | "code";
type CodeMode = "second_factor" | "client_trust";

export function SignInForm() {
  const { isLoaded, signIn, setActive } = useSignIn();
  const [step, setStep]       = useState<Step>("email");
  const [email, setEmail]     = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode]       = useState("");
  const [codeMode, setCodeMode] = useState<CodeMode>("client_trust");
  const [error, setError]     = useState("");
  const [debug, setDebug]     = useState("");   // visible status for troubleshooting
  const [loading, setLoading] = useState(false);

  if (!isLoaded) return null;

  const clerkError = (err: any) =>
    err?.errors?.[0]?.longMessage ?? err?.errors?.[0]?.message ?? String(err);

  const handleEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(""); setDebug("");
    setLoading(true);
    try {
      const res = await signIn!.create({ identifier: email });
      setDebug(`create status: ${res.status}`);
      setStep("password");
    } catch (err) {
      setError(clerkError(err));
    } finally {
      setLoading(false);
    }
  };

  const handlePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(""); setDebug("");
    setLoading(true);
    try {
      const result = await signIn!.attemptFirstFactor({ strategy: "password", password });
      const status = result.status as string;
      setDebug(`attemptFirstFactor status: ${status}`);

      if (status === "complete") {
        await setActive!({ session: result.createdSessionId });

      } else if (status === "needs_second_factor") {
        await signIn!.prepareSecondFactor({ strategy: "email_code" });
        setCodeMode("second_factor");
        setStep("code");

      } else if (status === "needs_client_trust") {
        // device-trust challenge: email_code runs through prepareFirstFactor
        const factors = (signIn!.supportedFirstFactors ?? []) as any[];
        const ef = factors.find((f: any) => f.strategy === "email_code");
        setDebug(`needs_client_trust — emailAddressId: ${ef?.emailAddressId ?? "none"}`);
        await signIn!.prepareFirstFactor({
          strategy: "email_code",
          emailAddressId: ef?.emailAddressId ?? ef?.email_address_id ?? "",
        });
        setCodeMode("client_trust");
        setStep("code");

      } else {
        setError(`Unhandled status: "${status}" — check debug line below`);
      }
    } catch (err) {
      setError(clerkError(err));
    } finally {
      setLoading(false);
    }
  };

  const handleCode = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(""); setDebug("");
    setLoading(true);
    try {
      const result = codeMode === "second_factor"
        ? await signIn!.attemptSecondFactor({ strategy: "email_code", code })
        : await signIn!.attemptFirstFactor({ strategy: "email_code", code });

      setDebug(`code attempt status: ${result.status}`);
      if (result.status === "complete") {
        await setActive!({ session: result.createdSessionId });
      } else {
        setError(`Unexpected status after code: ${result.status}`);
      }
    } catch (err) {
      setError(clerkError(err));
    } finally {
      setLoading(false);
    }
  };

  const inputCls =
    "w-full px-4 py-2.5 rounded-lg border border-gray-300 dark:border-gray-600 bg-white dark:bg-gray-800 text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500";
  const btnCls =
    "w-full py-2.5 rounded-lg bg-gray-900 hover:bg-gray-700 text-white font-medium transition-colors disabled:opacity-50";

  return (
    <div className="bg-white dark:bg-gray-900 rounded-2xl shadow-xl p-8 w-full max-w-md mx-auto">
      <div className="text-center mb-6">
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Enterprise RAG</h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
          {step === "email"    && "Sign in to your account"}
          {step === "password" && `Password for ${email}`}
          {step === "code"     && "Check your email for a verification code"}
        </p>
      </div>

      {step === "email" && (
        <form onSubmit={handleEmail} className="space-y-4">
          <input type="email" placeholder="Email address" value={email}
            onChange={e => setEmail(e.target.value)} required autoFocus className={inputCls} />
          {error && <p className="text-red-500 text-sm">{error}</p>}
          <button type="submit" disabled={loading} className={btnCls}>
            {loading ? "Checking…" : "Continue"}
          </button>
        </form>
      )}

      {step === "password" && (
        <form onSubmit={handlePassword} className="space-y-4">
          <input type="password" placeholder="Password" value={password}
            onChange={e => setPassword(e.target.value)} required autoFocus className={inputCls} />
          {error && <p className="text-red-500 text-sm">{error}</p>}
          <button type="submit" disabled={loading} className={btnCls}>
            {loading ? "Signing in…" : "Sign in"}
          </button>
          <button type="button" onClick={() => { setStep("email"); setError(""); setDebug(""); }}
            className="w-full text-sm text-gray-500 hover:text-gray-700 dark:hover:text-gray-300">
            Use a different email
          </button>
        </form>
      )}

      {step === "code" && (
        <form onSubmit={handleCode} className="space-y-4">
          <p className="text-sm text-gray-600 dark:text-gray-400 text-center">
            A 6-digit code was sent to <strong>{email}</strong>.<br />
            Check your Gmail inbox (all +suffix mails land there).<br />
            Dev bypass: <code className="bg-gray-100 dark:bg-gray-800 px-1.5 py-0.5 rounded font-mono">424242</code>
          </p>
          <input type="text" placeholder="6-digit code" value={code}
            onChange={e => setCode(e.target.value)} required autoFocus maxLength={6}
            className={inputCls + " text-center tracking-widest text-lg"} />
          {error && <p className="text-red-500 text-sm">{error}</p>}
          <button type="submit" disabled={loading} className={btnCls}>
            {loading ? "Verifying…" : "Verify"}
          </button>
        </form>
      )}

      {/* debug strip — remove after sign-in is stable */}
      {debug && (
        <p className="mt-4 text-xs text-center font-mono text-amber-600 dark:text-amber-400 break-all">
          {debug}
        </p>
      )}

      <p className="text-center text-xs text-gray-400 mt-4">
        Secured by Clerk · Development mode
      </p>
    </div>
  );
}
