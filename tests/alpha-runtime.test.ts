import { expect, test } from 'bun:test';
import { recentTurns, runtimeErrorText, visibleAnswer, withDeadline } from '../frontend/src/components/alpha/runtime';
test('preserves worker string rejection', () => {
  expect(runtimeErrorText('Error: GPU device lost')).toBe('Error: GPU device lost');
  expect(runtimeErrorText(new Error('Context overflow'))).toBe('Context overflow');
  expect(runtimeErrorText({message:'GPU fault'})).toBe('GPU fault');
  expect(runtimeErrorText(null)).toBe('Unknown browser inference error');
  expect(runtimeErrorText('x'.repeat(800)).length).toBe(600);
});
test('removes reasoning markers, refuses reasoning-only output', () => {
  expect(visibleAnswer('<think>\n\n</think>\nHello')).toBe('Hello');
  expect(visibleAnswer('<think>incomplete')).toBe('');
  expect(visibleAnswer('<think>internal</think>')).toBe('');
  expect(visibleAnswer('Plain answer')).toBe('Plain answer');
});
test('bounded history keeps latest question and complete pairs', () => {
  expect(recentTurns([{role:'user',content:'long long'},{role:'assistant',content:'prior'},{role:'user',content:'new'}],8)).toEqual([{role:'user',content:'new'}]);
  expect(() => recentTurns([{role:'user',content:'long'}],1)).toThrow();
});
test('deadlines preserve string error and reject a stalled call', async () => {
  await expect(withDeadline(Promise.resolve('ok'),100,'Test')).resolves.toBe('ok');
  await expect(withDeadline(Promise.reject('worker failure'),100,'Test')).rejects.toBe('worker failure');
  await expect(withDeadline(new Promise(()=>{}),10,'Test')).rejects.toThrow('Test timed out');
});
