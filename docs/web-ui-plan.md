# Plan: a web UI to control the blinds

**Status: plan only.** Nothing is built yet. The sign-in details are still to be decided.

## The idea

1. A person at a workplace scans a code there, and the UI opens.
2. They sign in with a username and password. Only someone who is signed in can use the UI.
3. They can then control only the blinds in front of them: up and down.

## Two parts, one UI

The plan is one UI for both the lights and the blinds. This repository covers the blinds part. The lights part is in [lights-bridge](https://github.com/BioNanomics/lights-bridge).

It builds on [PR 1](https://github.com/BioNanomics/blinds-bridge/pull/1), which is not merged yet.

## Open questions

To be decided before the work starts:

1. Sign-in: does each person get their own username and password, or does each workplace have one? Who creates them, and where are they kept?
2. Which blinds belong to which workplace, and who sets that up?
3. How long does someone stay signed in, and can they still control the blinds after they have left the workplace?
4. Where does the shared UI run, and which repository holds the part that both use?
5. What do up and down do for the blinds: all the way, or one level at a time? Is a stop needed?
6. Only one program can use the blinds port at a time, and the bridge for the Home app already does. How do changes from the UI get to the blinds?
7. The blinds do not report back whether they moved. What should the UI show after a tap?
