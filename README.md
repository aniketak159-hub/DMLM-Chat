# DMLM-Chat

A robust, persistent AI-powered chat application built with **Flask** and **SQLAlchemy**.

## Overview
DMLM-Chat provides a secure, session-isolated chat interface leveraging advanced AI models. It features user authentication, persistent chat history using a database, and an administrative dashboard for system monitoring.

## Key Features
- **User Authentication**: Secure signup and login with hashed passwords.
- **Session Isolation**: Each user's chat history is private to their account.
- **Admin Dashboard**: Centralized view of system usage, user activity, and message statistics.
- **Data Persistence**: Uses `Flask-SQLAlchemy` for robust data storage (SQLite for local, PostgreSQL for production).
- **Automated Migration**: Seamlessly migrates legacy file-based data (`.json`) to the database on first run.

## Tech Stack
- **Backend**: Python, Flask, Flask-SQLAlchemy
- **Frontend**: HTML/JS (native), Fetch API
- **Database**: PostgreSQL (Production/Render), SQLite (Local Dev)
- **Deployment**: Dockerized hosting on Render.com

## Setup & Deployment

### Local Development
1. Clone the repository.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the application:
   ```bash
   python kira_server.py
   ```
   *The app will automatically initialize a local `dmlm.db` SQLite database.*

### Production (Render)
1. Deploy the app to Render using the Docker configuration.
2. Add a **PostgreSQL** database service on Render.
3. Set the `DATABASE_URL` environment variable in your Render Web Service to the PostgreSQL connection string.
4. Deploy/Rebuild.

## Configuration
- `KIRA_API_KEY`: API key for the AI service.
- `DATABASE_URL`: Connection string for the production database.

---
*Built with [Claude Code](https://claude.com/claude-code)*
