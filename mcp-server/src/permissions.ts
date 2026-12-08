/**
 * Role-based access to school data.
 *
 * Rule: billing fields are visible to the `finance` role ONLY.
 *
 * The rule is enforced twice, on purpose (defence in depth):
 *   1. get_school_account only SELECTs billing columns when the caller may see
 *      them, so for support callers the values never leave the database.
 *   2. Every result is passed through `redactSchoolForRole` before it is
 *      returned, so a future change to the SQL cannot leak billing data.
 *
 * Both layers are "deny by default": anything that isn't exactly "finance"
 * gets the redacted view.
 */

export const ROLES = ["support", "finance"] as const;
export type Role = (typeof ROLES)[number];

/** Columns on `schools` that only finance may see. Keep in sync with db/schema.sql. */
export const BILLING_FIELDS = ["billing_status", "renewal_date", "annual_fee_usd"] as const;
export type BillingField = (typeof BILLING_FIELDS)[number];

export function canSeeBilling(role: Role): boolean {
  return role === "finance";
}

/**
 * Return a copy of `school` with billing fields removed unless `role` is finance.
 * Never mutates the input.
 */
export function redactSchoolForRole<T extends Record<string, unknown>>(
  school: T,
  role: Role,
): T | Omit<T, BillingField> {
  if (canSeeBilling(role)) {
    return { ...school };
  }
  const copy: Record<string, unknown> = { ...school };
  for (const field of BILLING_FIELDS) {
    delete copy[field];
  }
  return copy as Omit<T, BillingField>;
}
