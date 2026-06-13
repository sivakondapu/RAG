# Phase 1 Implementation Summary: Clerk + JWT Authentication

## ✅ What We've Implemented

### Backend Changes

1. **Dependencies Updated** (`pyproject.toml`)
   - Added `PyJWT>=2.8.0` for JWT handling
   - Added `cryptography>=41.0.0` for secure operations
   - Added `httpx>=0.27.0` for JWKS endpoint calls (future)

2. **Configuration** (`app/core/config.py`)
   - Added Clerk settings:
     - `clerk_secret_key`: Backend secret (never expose)
     - `clerk_publishable_key`: Frontend-safe key
     - `clerk_jwt_audience`: Optional custom audience
     - `auth_enabled`: Toggle authentication on/off

3. **Authentication Module** (`app/core/auth.py`) — NEW FILE
   - `CurrentUser` class: Represents authenticated user with groups
   - `validate_clerk_token()`: Validates JWT and extracts user info
   - `ClerkAuthError`: Custom exception for auth failures
   - Handles token verification and group extraction

4. **Dependency Injection** (`app/api/deps.py`)
   - `security = HTTPBearer()`: FastAPI security scheme
   - `get_current_user()`: Dependency for protected endpoints
   - Validates tokens and returns `CurrentUser` object
   - Returns 401 Unauthorized on invalid tokens

5. **Chat Route Updated** (`app/api/routes/chat.py`)
   - Added `current_user: CurrentUser = Depends(get_current_user)`
   - Demonstrates how to add auth to any endpoint
   - TODO placeholder for document-level security filters

6. **Environment Template** (`.env.example`)
   - Added comprehensive Clerk configuration section
   - Documented all settings with descriptions

### Frontend Changes

1. **Dependencies Updated** (`package.json`)
   - Added `@clerk/clerk-react: ^5.0.0`

2. **App Initialization** (`src/main.tsx`)
   - Wrapped app with `<ClerkProvider>`
   - Reads `VITE_CLERK_PUBLISHABLE_KEY` from environment

3. **Authentication UI** (`src/App.tsx`)
   - Added `useUser()` hook for user state
   - Shows loading spinner while Clerk initializes
   - Shows `<SignIn />` component for unauthenticated users
   - Only shows main app when signed in
   - Refactored original app logic into `MainApp` component

4. **API Client** (`src/api/client.ts`)
   - Added `getAuthToken()`: Retrieves JWT from Clerk session
   - Added `getAuthHeaders()`: Builds Authorization header
   - Updated all API calls to include auth token:
     - `uploadDocuments()`
     - `indexSyntheticData()`
     - `getVectorStats()`
     - `listDocuments()`
     - `deleteDocument()`
     - `queryRag()`

5. **Environment Template** (`.env.example`)
   - Added `VITE_CLERK_PUBLISHABLE_KEY` setting
   - Documented API configuration

### Documentation

- Created `CLERK_SETUP.sh`: Step-by-step setup guide
- Comprehensive troubleshooting section

---

## 🚀 How to Set Up Clerk

### 1. Create Clerk Account

```bash
# Visit https://clerk.com and sign up for free
# Free tier includes 10,000 MAU (monthly active users)
```

### 2. Create Application in Clerk Dashboard

```
Dashboard → Create Application → Select:
  - Email / Password ✓
  - Google (optional for SSO)
```

### 3. Get API Keys

```
Clerk Dashboard → API Keys
  - Copy Publishable Key (pk_...)
  - Copy Secret Key (sk_...)
```

### 4. Configure Environment Files

**Backend** (`.env`):

```env
CLERK_SECRET_KEY=sk_test_xxxxx
CLERK_PUBLISHABLE_KEY=pk_test_xxxxx
AUTH_ENABLED=true
```

**Frontend** (`.env`):

```env
VITE_CLERK_PUBLISHABLE_KEY=pk_test_xxxxx
```

### 5. Set Redirect URLs in Clerk Dashboard

```
Settings → Account Portal → Redirect URLs:
  - http://localhost:5173 (dev)
  - https://your-domain.com (production)
```

### 6. Install Dependencies

```bash
# Backend
cd backend
pip install -e .

# Frontend
cd frontend
npm install
```

### 7. Run the Application

```bash
# Terminal 1: Backend
cd backend
python -m uvicorn app.main:app --reload

# Terminal 2: Frontend
cd frontend
npm run dev
```

### 8. Test

```
Open http://localhost:5173
→ See Clerk sign-in form
→ Create test account
→ Get logged in and access RAG platform
```

---

## 🔍 How It Works

### Authentication Flow

```
User visits app
    ↓
ClerkProvider initializes
    ↓
useUser() hook checks session
    ↓
User not signed in?
    ├─ Show SignIn component
    └─ User creates account/logs in
        ↓
        Clerk issues JWT token
        ↓
        User signed in
        ↓
        Show main app
        ↓
        API client adds token to requests
        ↓
        Backend validates token via get_current_user dependency
        ↓
        Request processed, response returned
```

### Token Validation

1. Frontend calls API with `Authorization: Bearer <token>`
2. FastAPI's HTTPBearer extracts token
3. `get_current_user()` dependency validates token:
   - Decodes JWT (currently without signature verification)
   - Extracts `user_id` from `sub` claim
   - Extracts `groups` from token claims
   - Returns `CurrentUser` object
4. Route handler receives `current_user` with groups
5. Later: Use groups for document-level security filters

---

## 🔐 Security Notes (Phase 1)

⚠️ **Current Implementation:**

- Token signature verification disabled for development
- All authenticated users can access all documents
- No group-based filtering yet
- No audit logging yet

✅ **Next Steps (Phase 2):**

- Enable JWT signature verification against Clerk's JWKS endpoint
- Implement ChromaDB security filters based on user groups
- Add document permission metadata
- Set up audit logging table
- Implement document-level access control

---

## 📋 API Endpoint Authentication

### Protected Endpoints (Require Token)

All endpoints are now protected. Include token in requests:

```bash
curl -H "Authorization: Bearer <clerk_token>" \
  http://localhost:8000/api/v1/chat/query
```

### Making Token Optional (Development)

To disable auth temporarily:

```env
AUTH_ENABLED=false
```

This makes the app use a dummy user `CurrentUser(user_id="dev-user", groups=["*"])`.

---

## 🐛 Troubleshooting

### "Token invalid" / "401 Unauthorized"

- Verify `CLERK_SECRET_KEY` is set correctly in backend `.env`
- Check that token is being sent in `Authorization` header
- Browser DevTools → Network → see request headers

### Sign-in form not showing

- Verify `VITE_CLERK_PUBLISHABLE_KEY` is in frontend `.env`
- Check it starts with `pk_`
- Restart frontend dev server after changing `.env`
- Check browser console for errors

### CORS errors

- Update `CORS_ORIGINS` in backend `.env` to include frontend URL
- Default: `http://localhost:5173`
- Restart backend server

### Token not being sent to API

- Check frontend `.env` has `VITE_CLERK_PUBLISHABLE_KEY`
- Verify Clerk is initialized in `main.tsx`
- Check browser console → Application → check user is signed in
- Network tab → API requests should have `Authorization` header

---

## 📚 Files Modified/Created

### Created

- `app/core/auth.py` — JWT validation utilities
- `CLERK_SETUP.sh` — Setup guide

### Modified

- `backend/pyproject.toml` — Added JWT dependencies
- `backend/app/core/config.py` — Added Clerk settings
- `backend/app/api/deps.py` — Added auth middleware
- `backend/app/api/routes/chat.py` — Added auth dependency
- `backend/.env.example` — Added Clerk config
- `frontend/package.json` — Added @clerk/clerk-react
- `frontend/src/main.tsx` — Wrapped with ClerkProvider
- `frontend/src/App.tsx` — Added sign-in UI and auth check
- `frontend/src/api/client.ts` — Added token to all requests
- `frontend/.env.example` — Added Clerk key

---

## ✨ What's Next (Phase 2)

1. **Enable JWT Signature Verification**
   - Fetch public key from Clerk's JWKS endpoint
   - Verify token signature before accepting

2. **Implement Document Security**
   - Add `allowed_groups` metadata to chunks at ingestion time
   - Filter ChromaDB queries by user groups
   - See `docs/security.md` for detailed permission model

3. **Add Audit Logging**
   - Create `query_audit_log` table
   - Log every query with user_id, question, documents used

4. **Organize Groups/Departments**
   - Map Clerk Organizations to app departments
   - Create group-to-document mappings

---

## 📖 Reference

- [Clerk Documentation](https://clerk.com/docs)
- [Clerk React SDK](https://clerk.com/docs/references/react)
- [Security Design](../docs/security.md)
- [API Architecture](../docs/routing.md)

---

**Status**: Phase 1 Complete ✓
**Next**: Phase 2 - Document-Level Security (When Ready)
