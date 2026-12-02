> Source: znectAI standards v2, decisions/P-ADR-008-screens-designed.md. Do not edit here:
> amend it with a project ADR, or change the standard.

# P-ADR-008 Screens are designed before they are built, and the owner approves them
Status: Accepted · 2026-12-02 · decided by Ravi (architect)

## Context
demo-portal's design (design-v1) fixed the web UI's data (view models, P-ADR-003) but not its
screens. The plan then had screen stories with no web app to put them in, a privacy page that no
story built, and every implementer would have invented its own layout. The owner would first
have seen the screens at acceptance, the most expensive time to say "that's not what I meant".

## Decision
1. **Every project with a web UI has `specs/architecture/screens.md`**, written by the architect
   with the rest of the design:
   - `## Screens`: one table row per screen,
     `| Screen | Route | Login | Serves | View models |`, the screen as `**P1 Pick a time**`
     (a letter for the surface and a number). "Serves" names the acceptance criteria
     (`UC-001.AC2`) the screen shows; "View models" names the web consumer's examples
     (`EX-WEB-1`) that fix what it shows.
   - `## Navigation`: one Mermaid flowchart of every screen and how the user moves between them,
     including the error paths (a lost slot goes back to the slot list).
   - `## Wireframes`: one block per screen at the narrowest supported width, headed with the
     screen's bold name, with every state (loading, empty, each error) listed under it. They fix
     content, order and states, not visual style.
   - `## Accessibility`: how the screens meet the project's usability requirement.
2. **Every state a screen shows has a view-model example** in the web consumer spec. Every
   example of the web consumer is on at least one screen, and every criterion a screen serves
   exists. So the plan, which must build every example, builds every screen state.
3. **The owner approves the screens at gate 2**, played back in plain words, while the technical
   reviewer still signs the design off.
4. Visual style (colours, type, components) is not designed per project: the web-app story picks
   one accessible component library and every screen uses it.

## Consequences
- Screen stories have something to build against, and the reviewer something to check against.
- The design run is longer, and gate 2 has one more conversation, with the owner.
- The checker can tell that screens exist and trace to criteria and view models; only the
  owner's playback tells whether they are right.
- Existing projects adopt it with a project ADR (or a change request) that adds `screens.md`.
