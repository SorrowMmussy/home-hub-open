// Plain words for the action codes of the security log and the household log. One map for both
// pages; a code that is not here shows as the code itself.
const ACTIONS: Record<string, string> = {
  user_created: 'Account made',
  owner_changed: 'Became the owner',
  person_joined: 'Joined the Hub',
  person_renamed: 'Name changed',
  person_deactivated: 'Deactivated (cannot sign in)',
  person_reactivated: 'Activated again',
  person_purged: 'Account deleted',
  password_changed: 'Password changed',
  password_reset_used: 'Password reset with a link',
  reset_link_made: 'Password reset link made',
  invite_made: 'Invite link made',
  invite_revoked: 'Invite link revoked',
  modules_changed: 'Module access changed',
  space_created: 'Shared space made',
  space_renamed: 'Shared space renamed',
  space_archived: 'Shared space deleted',
  space_purged: 'Shared space data removed',
  member_invited: 'Invited to a shared space',
  member_joined: 'Joined a shared space',
  member_declined: 'Declined a shared space',
  member_left: 'Left a shared space',
  member_removed: 'Removed from a shared space',
  member_role: 'Role in a shared space changed',
}

export function actionLabel(code: string): string {
  return ACTIONS[code] ?? code
}

const ROLES: Record<string, string> = {
  owner: 'Owner',
  adult: 'Adult',
  manager: 'Manager',
  editor: 'Can change',
  viewer: 'Can look',
}

export function roleLabel(role: string): string {
  return ROLES[role] ?? role
}
