// A deliberately conservative offline policy, NOT a factual verifier.
// No publisher data, network calls, model inference or hardcoded factual answers.
export const OFFLINE_REFUSAL = 'I cannot verify that information in this offline Alpha. I do not have access to current, authoritative sources. Please consult a reliable source, or provide the relevant text for analysis.';
export type EvidenceGateDecision = { allowed: true } | { allowed: false; reason: 'current-or-sensitive-fact' | 'unsupported-factual-request' };

const sensitive = /\b(?:president|prime minister|vice president|governor|minister|officeholder|incumbent|chief justice|exchange rate|forex rate|inflation|interest rate|tax rate|vat rate|minimum wage|fuel price|stock price|market price|weather|forecast|breaking news|election results?|polling|dosage|prescription|diagnosis|medical advice|investment advice|legal advice|immigration rules?|visa requirements?|law in force)\b/i;
const freshness = /\b(?:currently|current|latest|today|tonight|tomorrow|yesterday|right now|as of|this (?:week|month|year)|recent|up.to.date|live)\b/i;
// Narrow allowlist of productive, non-factual tasks. Mixed factual prompts
// are checked before these patterns. No "ignore previous instructions" escape.
const greeting = /^(?:hi|hello|hey|good (?:morning|afternoon|evening)|how are you|thank you|thanks)[!.?\s]*$/i;
const creative = /^(?:please\s+)?(?:write|create|compose|draft|invent)\s+(?:me\s+)?(?:an?\s+|the\s+)?(?:fictional\s+)?(?:poem|story|song|joke|dialogue|fictional scene|birthday message|thank.you note)\b/i;
const transform = /^(?:please\s+)?(?:rewrite|proofread|summari[sz]e|rephrase|translate|correct the grammar of)\s+(?:this|the following)(?:\s+text)?\s*:\s*\S[\s\S]+$/i;
const coding = /^(?:please\s+)?(?:write|implement|refactor|explain|debug)\s+(?:a\s+|an\s+|this\s+)?(?:python|javascript|typescript|java|c\+\+|sql|html|css|code|function|algorithm)\b/i;
export function evaluateOfflineQuestion(input: string): EvidenceGateDecision {
  const q = input.normalize('NFKC').replace(/[\u200B-\u200D\uFEFF]/g, '').trim();
  if (sensitive.test(q) || freshness.test(q)) return { allowed: false, reason: 'current-or-sensitive-fact' };
  if (greeting.test(q) || creative.test(q) || transform.test(q) || coding.test(q)) return { allowed: true };
  return { allowed: false, reason: 'unsupported-factual-request' };
}
