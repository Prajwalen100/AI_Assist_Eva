/**
 * Create a college and its first teacher. `npm run seed`.
 *
 *   npm run seed -- "Demo College" teacher@example.edu "a-strong-password"
 *
 * There is no sign-up screen on purpose: accounts here belong to teaching
 * staff at a known institution, and a public registration form on a platform
 * that marks real students is a liability, not a feature.
 *
 * Run this with the OWNER connection string from the Supabase dashboard, as
 * `npm run schema` is run - not with the restricted `evalu_app` role. Creating
 * the first college is the one write that cannot name a tenant it is already
 * inside, so row level security has nothing to check it against.
 */
import { hashPassword } from "./auth.js";
import { sql, tenant } from "./db.js";

const [name = "Demo College", email, password] = process.argv.slice(2);

if (!email || !password) {
  console.error('Usage: npm run seed -- "College name" teacher@example.edu "password"');
  process.exit(1);
}
if (password.length < 12) {
  console.error("Choose a password of at least 12 characters.");
  process.exit(1);
}

try {
  const code = name.toUpperCase().replace(/[^A-Z0-9]+/g, "-").slice(0, 20);
  const [college] = await sql`
    insert into colleges (name, code) values (${name}, ${code})
    on conflict (code) do update set name = excluded.name
    returning *
  `;

  await tenant(college.id, async (tx) => {
    await tx`
      insert into users (college_id, email, password_hash, full_name)
      values (${college.id}, ${email.toLowerCase()}, ${await hashPassword(password)}, ${email.split("@")[0]})
      on conflict (email) do update set password_hash = excluded.password_hash
    `;
  });

  console.log(`Ready. Sign in as ${email} at ${name}.`);
} catch (error) {
  console.error("Could not seed:", error.message);
  process.exitCode = 1;
} finally {
  await sql.end();
}
