-- Apply as the existing scheduler owner after verifying the production domain.
-- Sub-minute dispatch limits rounding delays without polling a source early.
select cron.schedule('watchdog-poll', '20 seconds', $job$
  select net.http_post(
    url := 'https://internet-watchdog.vercel.app/api/internal/poll',
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'Authorization', 'Bearer ' || (
        select decrypted_secret from vault.decrypted_secrets where name='watchdog_poll'
      )
    ),
    body := '{}'::jsonb, timeout_milliseconds := 58000
  )
  where exists (
    select 1 from watchdog.jobs
    where (status='pending' and next_run_at<=now())
       or (status='running' and lease_until<=now())
  ) or exists (
    select 1 from watchdog.notification_outbox n
    join watchdog.notification_channels c on c.id=n.channel_id and c.user_id=n.user_id
    where n.status in ('pending','sending') and n.next_attempt_at<=now()
      and c.enabled and c.verified_at is not null
  );
$job$);
