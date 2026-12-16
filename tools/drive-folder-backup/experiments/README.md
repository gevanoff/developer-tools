# Single-prompt backup setup probe

This proof is not packaged with the application and does not activate a task. The product path is: select one folder (or an explicitly authorized folder set) and time in the app, authorize in a single native Windows password dialog, register disabled, verify task identity / action / recurrence, then enable and show the next run. No clipboard and no Task Scheduler window switching in the primary flow. Keep PR #42's native import as a diagnostic fallback rather than silently falling back or elevating.

The helper runs as the same Windows identity. It validates a disabled, Password-logon, least-privilege disposable task for that identity. It uses a no-save Windows CredUI prompt. Password input and the COM BSTR stay in the setup process, not the parent app, files, arguments, environment, or logs. The helper clears its owned unmanaged buffers. Task Scheduler, not the app, controls storage of the credential needed for signed-out runs. The setup attempt is not itself permission to widen backup sources.

## Evidence and next gate

- Initial x64 probe compiled and Windows Task Scheduler's validation-only operation accepted a valid fixture, rejected an enabled and cross-account definition, and left no registered task.
- Revised probe exercises the same IDispatch argument path for validation and registration. It compiled; Windows Application Control blocked running that revised unsigned executable on LiltForge. Do not bypass the policy. Use the approved signing or allowlisting path for review and testing.
- No actual password prompt, creation, or activation was run for this prototype. Before packaging, exercise native validation and actual cancellation, credential rejection, duplicate refusal, successful disabled registration, strict re-read, activation, next-run readback, and one signed-out disposable Drive upload and checksum restore. Production user-profile sources are separate and require least-readable source scopes, credential/config exclusions, and destination audience review.
