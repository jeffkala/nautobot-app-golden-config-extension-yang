# Getting Started with the App

This document provides a step-by-step tutorial on how to get the App going and how to use it.

## Install the App

To install the App, please follow the instructions detailed in the [Installation Guide](../admin/install.md).

## First steps with the App

The quickest way to try the app is the development environment with its Nokia SR Linux lab, which needs only Docker:

1. Follow the [Development Environment](../dev/dev_environment.md) guide to build and start Nautobot.
2. Run `invoke lab-up`. It deploys two SR Linux nodes with containerlab and creates the matching Location, Platform, Software Versions, Devices, management IPs and Secrets Group in Nautobot.
3. Open the Devices list in Nautobot: `srl1` and `srl2` are ready for Golden Config.

## What are the next steps?

Discovery, module adoption and YANG compliance rules are added in the next releases. This guide will walk from install to a first YANG compliance result on the lab once they land.

You can check out the [Use Cases](app_use_cases.md) section for more examples.
