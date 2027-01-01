# What we changed, and why

## The problem
On a free Apple ID, SideStore enforces a **3-active-app limit**. A kernel-r/w
bypass (lara / lara-f2 + DarkSword) already removes the *OS-level* enforcement —
it strips `com.apple.installd.validatedByFreeProfile` from each app bundle, so
iOS itself stops blocking extra apps (that's the "all green checks" state).

But SideStore keeps its **own** bookkeeping of the limit, independent of the OS.
After the OS bypass, SideStore still:
- refuses to activate more than 3 apps ("Cannot Activate More than 3 Apps"), and
- only refreshes the 3 it considers active, leaving the extras to expire.

A "Disable App Limit" toggle exists in SideStore's code for exactly this, but
it's hidden/ungated in current builds, so there's no way to flip it from the UI.

## The two limits (only one is ours to touch)
- **3 active apps** — SideStore's internal cap. *This is what we remove.*
- **10 App IDs / 7 days** — Apple's server-side quota. Neither this patch nor
  lara changes it; it's the real ceiling.

## The change
SideStore reads the toggle through an `@objc` property **`isAppLimitDisabled`**.
Every enforcement path (install / activate / refresh) consults it via
`objc_msgSend`. We patch that property's getter to return **true**
unconditionally — identical in effect to someone flipping the hidden switch on.

That's the whole change. One getter. Nothing else.

### What we deliberately did NOT touch
Our first attempt also forced **`activeAppsLimit`** (the limit *number*) from 3
to 99. That crashed the "My Apps" screen on open: that view uses the number to
size its active-apps section, and 99 rows against a much shorter data array reads
out of bounds. The fix was to leave `activeAppsLimit` at its real value and rely
solely on `isAppLimitDisabled = true` — which is exactly how the legitimate
toggle behaves, so it's a configuration the app is actually built to handle.

## How the getter is located (offset-independent)
Addresses move every nightly, so we never hardcode them. The patcher resolves
the getter from stable metadata:

1. Find the selector string `isAppLimitDisabled` in `__objc_methname`.
2. Decode the chained-fixup rebases on `__objc_selrefs` to map that string to its
   selector-reference slot.
3. Walk the relative Objective-C method lists; the entry whose name points at that
   slot gives the method's IMP (the `@objc` getter thunk).
4. Disassemble the thunk and follow its one in-module `bl` to the inner native
   getter (the thunk just wraps it).
5. Overwrite the inner getter's first two instructions with:
   ```
   mov w0, #1    ; 20 00 80 52
   ret           ; c0 03 5f d6
   ```

Because step 1 keys off the selector *name*, the same script works across builds
even as every address shifts. If the thunk shape ever changes and the inner
can't be found, it falls back to patching the thunk IMP directly (same effect).

## Scope / safety
- Only the bytes of that one getter change; the rest of the binary is identical.
- The patch invalidates the code signature, which is fine — sideloading resigns
  on install.
- Same bundle ID (`com.kdt.livecontainer` + your team-ID suffix) → same App ID →
  no new weekly slot consumed; installing over the top preserves data.

## Using the result
The bypass isn't sticky at the OS layer: lara's "3 App Bypass" still has to be
reapplied after a reboot or after sideloading a new app. This patch removes the
SideStore-side block permanently (per install), so once the OS side is active,
Activate/Refresh cover all your apps up to Apple's 10-App-ID ceiling.
