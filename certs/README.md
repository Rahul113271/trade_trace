# Supabase PostgreSQL CA

supabase-ca.crt is a public CA certificate downloaded over verified HTTPS from:
https://supabase-downloads.s3-ap-southeast-1.amazonaws.com/prod/ssl/prod-ca-2021.crt

The source URL was verified against Supabase's official dashboard source:
https://github.com/supabase/supabase/blob/master/apps/studio/hooks/custom-content/custom-content.json

The API and scorer connections use sslmode=verify-full with this CA, verifying both
the certificate chain and the supplied Session pooler hostname. This file is public
trust material, not a private key. Review certificate updates through official sources.
