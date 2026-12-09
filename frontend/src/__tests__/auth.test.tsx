import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CodeVerification, PasswordInput, PasswordStrength } from "@/components/auth";
import { checkPassword } from "@/lib/password";

describe("password policy (mirrors backend/app/auth/security.py)", () => {
  it.each([
    ["short", false],
    ["password", false],
    ["Learner-key-1", true],
    ["correct horse battery staple", true],
    ["aaaaaaaaaaaaaaaa", false],
  ])("%s -> ok=%s", (pw, ok) => {
    expect(checkPassword(pw).ok).toBe(ok);
  });

  it("rejects passwords containing the email or name", () => {
    expect(checkPassword("Student-pass-1", "student@college.edu").ok).toBe(false);
    expect(checkPassword("Gamma-pass-77", "x@y.edu", "Gamma Institute Registrar").ok).toBe(false);
  });

  it("shows a strength label", () => {
    render(<PasswordStrength password="Learner-key-1" />);
    expect(screen.getByText(/Fair|Good|Strong/)).toBeInTheDocument();
  });
});

describe("PasswordInput", () => {
  it("toggles visibility", async () => {
    render(<PasswordInput aria-label="Password" defaultValue="secret-value" />);
    const input = screen.getByLabelText("Password");
    expect(input).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input).toHaveAttribute("type", "text");
  });
});

describe("CodeVerification", () => {
  it("submits automatically after six digits and shows server errors", async () => {
    const onVerify = vi.fn().mockRejectedValueOnce({ response: { data: { detail: "The code is incorrect or has expired." } } });
    render(<CodeVerification email="a@college.edu" purposeText="test" onVerify={onVerify} onResend={async () => undefined}
      deliveryNote="Email is not configured on this server (development mode)." />);
    expect(screen.getByText(/development mode/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Verification code"), "12a3456");
    await waitFor(() => expect(onVerify).toHaveBeenCalledWith("123456"));
    expect(await screen.findByText("The code is incorrect or has expired.")).toBeInTheDocument();
  });
});
