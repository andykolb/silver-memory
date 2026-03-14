# Code Review: GridWise2

**Repository:** https://github.com/andykolb/gridwise2.git
**Stack:** React 18 + TypeScript + Vite + Supabase + Tailwind CSS + shadcn/ui + Framer Motion
**Purpose:** Gamified energy market learning app (Duolingo-style) with quizzes, leaderboards, achievements, and an AI chat agent. Bilingual (EN/DE).

---

## Critical Issues

### 1. `.env` file committed to the repository
**File:** `.env`
**Severity:** HIGH
The `.env` file containing `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` is checked into git. While Supabase anon keys are designed to be public (enforced by RLS), committing `.env` files is a bad practice — it trains the habit of putting secrets in tracked files, and if a service key is ever added here, it will be exposed. The `.gitignore` should include `.env` and credentials should come from environment configuration.

### 2. Supabase is not actually used for data persistence
**Severity:** HIGH
The app has Supabase auth (`AuthContext.tsx`) and a `profiles` table migration, but **all user data is stored in localStorage** (`UserContext.tsx`). The `profiles` table is created on signup via trigger but never read from or written to by the app. This means:
- User progress is lost when switching devices/browsers
- The leaderboard is entirely fake (hardcoded mock data in `content.ts`)
- The profiles table accumulates rows that are never updated
- Auth and data are completely disconnected — a user logs in via Supabase but the app checks `localStorage` for onboarding state

### 3. Stale closure bug in `addXP`
**File:** `src/context/UserContext.tsx:194-229`
`addXP` uses `useCallback` with `[user]` dependency but calls `unlockAchievement` inside it, which also reads `user` via closure. If `addXP` and `unlockAchievement` fire in the same render cycle, `unlockAchievement` will operate on a stale `user` snapshot because `setUserState` in `addXP` hasn't re-rendered yet. Multiple `setUserState` calls in different functions will overwrite each other. The fix is to use functional updater form: `setUserState(prev => ...)`.

### 4. Multiple competing `setUserState` calls cause state overwrites
**File:** `src/context/UserContext.tsx`
Several methods (`addXP`, `completeQuiz`, `askQuestion`, `incrementStreak`, `unlockAchievement`, `markNuggetAsRead`) all do `setUserState({ ...user, ... })` using the current `user` reference. When two of these fire close together (which happens frequently — e.g., completing a quiz calls both `addXP` and `completeQuiz`), the second one overwrites the first because both spread the same `user` snapshot. All of these should use `setUserState(prev => ({ ...prev, ... }))`.

---

## Security Concerns

### 5. No input sanitization on chat
**File:** `src/components/chat/AgentChat.tsx`
User input is rendered directly via `{message.content}` inside a `<p>` tag. React auto-escapes by default so XSS is prevented, but if this ever connects to a real AI backend, the response content should also be sanitized, and there should be rate limiting on the client side to prevent spam.

### 6. RLS policy allows all users to read all profiles
**File:** `supabase/migrations/...sql:29-30`
`CREATE POLICY "Users can view all profiles" ... USING (true)` — exposes all profile data to any authenticated user. This is acceptable for a leaderboard, but the table includes `referral_code`, `referred_by`, `email` (via join to auth.users). Consider a more restrictive SELECT policy or a view that only exposes leaderboard-relevant fields.

---

## Architectural Issues

### 7. Dual onboarding flow creates confusion
The app has **two separate auth/onboarding paths** that don't coordinate:
- **Supabase Auth** (`Auth.tsx` + `AuthContext.tsx`): Email/password or Google OAuth login
- **In-app onboarding** (`OnboardingFlow.tsx` + `UserContext.tsx`): Language, interests, assessment, name

A user must complete Supabase auth first, then complete the in-app onboarding (which stores to localStorage). There's also a `handleLogin` in `OnboardingFlow` that bypasses the assessment — but this is a dead path because the Supabase `ProtectedRoute` already gates access. This is confusing and will break when trying to persist data to Supabase.

### 8. No routing — SPA with manual view state
**File:** `src/pages/Index.tsx:16-76`
The entire app lives on a single route (`/`) with view switching managed by `useState<View>`. This means:
- No URL-based navigation (can't bookmark or share a direct link to quiz/leaderboard)
- Browser back button doesn't work within the app
- No code splitting possible — all views are bundled together

Consider using React Router (already a dependency) for internal navigation.

### 9. Chat agent is entirely mocked
**File:** `src/components/chat/AgentChat.tsx:47-71`
The "AI Agent" chat is a keyword-matching mock that returns canned responses from `content.ts`. This is fine for a prototype, but the UI suggests it's a real AI assistant. There's no API integration, no streaming, and no error handling for a real backend.

---

## Code Quality Issues

### 10. `incrementStreak` called unconditionally on every home page visit
**File:** `src/components/home/LearningHome.tsx:33-38`
`incrementStreak()` is called in a `useEffect([], [])` on mount. Since `incrementStreak` isn't in the dependency array, ESLint would flag this. More importantly, navigating away from home and back triggers it again. While the function has date-checking logic, it still calls `setUserState` on every visit, causing unnecessary re-renders.

### 11. Random daily nugget changes on every navigation
**File:** `src/components/home/LearningHome.tsx:36-37`
`Math.floor(Math.random() * dailyNuggets.length)` runs on every mount of `LearningHome`. A "daily" nugget should be deterministic per day (e.g., seeded by the date). Currently, navigating away and back shows a different nugget.

### 12. `handlePlayAgain` uses `window.location.reload()`
**File:** `src/components/quiz/QuizDuel.tsx:183-185`
Full page reload to restart a quiz duel is heavy-handed. Should reset component state instead.

### 13. `onKeyPress` is deprecated
**File:** `src/components/chat/AgentChat.tsx:265`
`onKeyPress` is deprecated in React. Use `onKeyDown` instead.

### 14. Quiz perfect score check is off-by-one
**File:** `src/components/quiz/QuizMode.tsx:80-82`
When the last question is answered correctly, `correctCount` is updated via `setCorrectCount(prev => prev + 1)` in `handleAnswer`, but `handleNext` reads `correctCount` before the state update has flushed. So on the last question, `correctCount` is still the pre-increment value, meaning a perfect score (5/5) would show `correctCount === 4` when the check `correctCount === questions.length` runs. The perfect score achievement will never trigger.

### 15. Timer `handleTimeUp` has stale closure reference
**File:** `src/components/quiz/QuizDuel.tsx:70-85`
The timer `useEffect` references `handleTimeUp` which captures `selectedAnswer` in its closure, but `handleTimeUp` isn't in the dependency array. If the user selects an answer right as time expires, the timer callback may override with the stale state.

### 16. Unused imports and excessive component library
The project imports ~40 shadcn/ui components but only uses a handful (Button, Input, Progress, Tabs, Toast). The unused components add bundle weight. Similarly, `@playwright/test` is in `dependencies` instead of `devDependencies`.

---

## UX / Product Concerns

### 17. Leaderboard is entirely fake
**File:** `src/data/content.ts` (mockLeaderboard)
The leaderboard mixes the real user's localStorage XP with hardcoded mock users. This will feel dishonest once users realize none of the "competitors" are real. The Supabase profiles table exists but isn't queried.

### 18. Quiz duel opponent is a local bot
The "Quiz Duel" feature suggests multiplayer but is actually a client-side bot with a 70% accuracy rate. The bot's answers are random — not based on actual knowledge. No real matchmaking or async multiplayer exists.

### 19. Invite/referral system doesn't validate codes
**File:** `src/context/UserContext.tsx:175-192`
`processReferral` stores referral data to `localStorage` and logs to console, but never validates whether the referral code belongs to a real user. The "+100 XP for each invite" promised in the UI is never actually granted (the code only grants 25 XP bonus to the invitee).

### 20. No error boundaries
If any component throws (e.g., due to missing data in localStorage), the entire app white-screens. Consider adding React error boundaries, especially around the quiz and chat features.

---

## Summary

| Category | Count |
|----------|-------|
| Critical (data loss, state bugs) | 4 |
| Security | 2 |
| Architecture | 3 |
| Code quality | 7 |
| UX / Product | 4 |

**Overall:** This is a well-structured prototype with a polished UI and good bilingual support. The main risk areas are: (1) localStorage-only persistence despite having Supabase configured, (2) state management bugs from non-functional `setUserState` calls, and (3) mock features (AI chat, leaderboard, multiplayer) that present as real. The foundation is solid — addressing the state management issues and connecting Supabase for persistence would make this production-viable.
