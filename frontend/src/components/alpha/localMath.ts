export function exactLocalCalculation(input: string): string | null {
  const q = input.normalize('NFKC').trim();
  const match = /^(?:(?:what is|calculate|compute)\s+)?(-?\d{1,9})\s*([+\-*/×÷])\s*(-?\d{1,9})\s*[?=]?$/i.exec(q);
  if (!match) return null;
  const a = BigInt(match[1]), b = BigInt(match[3]);
  let value: string;
  switch (match[2]) {
    case '+': value = String(a + b); break;
    case '-': value = String(a - b); break;
    case '*': case '×': value = String(a * b); break;
    case '/': case '÷': {
      if (b === BigInt(0)) return 'Division by zero is undefined.';
      if (a % b === BigInt(0)) value = String(a / b);
      else {
        let x = a < BigInt(0) ? -a : a, y = b < BigInt(0) ? -b : b;
        while (y !== BigInt(0)) { const t = x % y; x = y; y = t; }
        const sign = (a < BigInt(0)) !== (b < BigInt(0)) ? '-' : '';
        value = sign + String((a < BigInt(0) ? -a : a) / x) + '/' + String((b < BigInt(0) ? -b : b) / x);
      }
      break;
    }
    default: return null;
  }
  return match[1] + ' ' + match[2] + ' ' + match[3] + ' = ' + value;
}
