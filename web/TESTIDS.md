# data-testid list for the end-to-end test

The language is a cookie, `tw_lang` (`hi` by default, or `en`). Assert on test ids and `data-*`
attributes, not on wording.

## Everywhere
| id | what |
|---|---|
| `nav-home`, `nav-tell`, `nav-skills`, `nav-profile` | header links |
| `lang-switch` | Hindi / English |
| `simulated-label` | the "simulated office" label |
| `sample-data` | banner, only with `TW_FIXTURES=1` |
| `loading`, `empty`, `problem` | loading, nothing yet, and error states |

## `/`
`choose-asha`, `choose-ravi`, `choose-meena`, `choose-desk`, `choose-lab`

## `/[citizen]`
| id | what |
|---|---|
| `talk-button` (`data-mode`: idle, held, tapped), `no-mic` | hold, or tap twice, to speak |
| `tell-text`, `tell-submit` | type the request |
| `heard`, `heard-open-case` | what was understood |
| `needs-yes`, `approval-link` (`data-action`) | waiting approvals |
| `case-link` (`data-task`, `data-state`) | one per case |

## `/[citizen]/cases/[id]`
| id | what |
|---|---|
| `back` | to the case list |
| `case-state` (`data-state`), `next-wake`, `open-approval`, `listen` | current state |
| `question` | one per open question |
| `answer-yes`, `answer-no` | yes/no questions |
| `answer-input`, `answer-submit` | typed answers |
| `answer-LOOK_AGAIN`, `answer-SEND_AGAIN`, `answer-PREPARE_AGAIN`, `answer-READY`, `answer-AFFECTED`, `answer-NOT_AFFECTED` | choices the agent offers |
| `paper-file`, `paper-submit` | the upload, inside `question` (a paper the case waits on) or `warning-paper` |
| `answer-none` | say there is no such paper |
| `warnings`, `warning` (`data-result`) | advice from learned checks, on the case and approval pages |
| `warning-paper` | the upload beside a warning |
| `apply-fix` (`data-move`) | take a value from a paper, or (`data-move="ADD_DECLARATION"`) add a statement |
| `warning-statement` | the box to tick before a statement can be added; never ticked for the person |
| `preparing` | the approval no longer counts and the new form is not here yet |
| `office-letter` | the newest letter from the office; the parts below are inside it |
| `letter-translation-mark` | says the text under it is a machine translation; only with a translation |
| `letter-translation` | the letter in the person's language; only with a translation |
| `letter-original` | the office's own words, always |
| `receipt` | the office's signed decision, once accepted |
| `timeline` | each `li` has `data-code`, newest first |
| `cancel-case`, `cancel-case-yes` | stop the work |

## `/[citizen]/approve/[id]`
| id | what |
|---|---|
| `preview`, `field-{field_name}` (`data-changed`), `attachments` | what will be sent |
| `declarations`, `declaration-{CODE}` | tick every one before `approve-yes` enables |
| `draft-changed`, `read-new` | the draft changed; acknowledge the new one |
| `time-left` | until the approval expires |
| `approve-yes`, `approve-no`, `approve-result`, `approve-back` | answer |

## `/[citizen]/skills`
`skill` (`data-status`), `skill-publish`, `skill-unpublish`, `skill-rollback`,
`skill-rollback-yes`, `skill-revoke`, `skill-revoke-yes`, `needs-yes`, `approval-link`

A newly learned skill has status `draft`. Approve its `ACTIVATE_SKILL` link before
`skill-publish` appears. Publishing is a second approval.

## `/p/[citizen]`
`agent-handle`, `public-skill`, `request-agent`, `request-task`, `request-skill`, `request-sent`

## `/desk`
| id | what |
|---|---|
| `signin-officer`, `signin-clerk`, `signout`, `desk-role` (`data-role`) | session |
| `queue-item`, `filing` | queue and the opened filing |
| `make-draft`, `draft`, `use-draft` | the office agent's draft |
| `clerk-cannot-decide` | shown to the clerk |
| `outcome-ACCEPTED`, `outcome-REFUSED`, `letter`, `letter-lang`, `internal-note`, `record-decision`, `decision-recorded` | the officer's decision |

## `/lab`
| id | what |
|---|---|
| `clock-1`, `clock-3`, `clock-8`, `clock-result` | move every clock |
| `kill-agent`, `kill-point`, `kill-worker`, `worker` | kill a worker; the restart takes a few seconds |
| `drop-reply` | the office drops its next reply |
| `change-rule`, `rule-result` | publish the new exam rule |
| `bad-agent`, `bad-sentence`, `bad-link`, `bad-phone`, `bad-signature`, `bad-result` | send a bad skill |
| `counts`, `recount` | what the office holds |
