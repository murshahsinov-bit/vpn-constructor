# How we made a VPN client feel like one product across platforms

Engineering notes from TASKO VPN: how a single brand, one API and typed connection states keep Android, desktop and iOS builds consistent.

## One source of truth

Plans, promo codes and subscription status come from one worker API. The website, Telegram bot and mobile app never hardcode prices. When the API changes, every surface sees the same update.

![Website and cabinet](../screenshots/site.png)

## Auto instead of a country list

The main screen has a single connect button. The client picks the best node by latency and keeps the server table out of the way. Advanced users still can inspect nodes, but the default flow stays simple.

![Node list](../screenshots/app-servers.png)

## Typed failures

A raw network exception is not a user-facing message. We map failures to a small enum: no license, subscription error, no servers, missing VPN permission, all nodes failed. Each state maps to one action — retry or open the bot.

## Fallback endpoints

The app, bot and desktop launcher use the canonical API plus four public fallback hosts. Transport errors move to the next host; a real HTTP response stays authoritative. That keeps sign-up and update checks working during short network outages.

Project site: https://vpn-auth.de1.netrun.io · Telegram: @taskovpnbot
