# frozen_string_literal: true

require 'json'
require 'yaml'

# Advisory only: GitLab's upstream list describes required minor-version stops,
# not the latest patch release or the state of an installed database.
module NativeUpgradePlan
  module_function

  def version(value)
    match = /\Av?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\z/.match(value.to_s.strip)
    raise ArgumentError, "Expected a stable X.Y.Z version: #{value.inspect}" unless match

    match.captures.map(&:to_i)
  end

  def plan(from, to, upstream_stops)
    current = version(from)
    target = version(to)
    raise ArgumentError, 'Downgrades are not supported' if (current <=> target).positive?
    raise ArgumentError, 'Missing upstream upgrade path' unless upstream_stops.is_a?(Array) && !upstream_stops.empty?

    stops = upstream_stops.map do |entry|
      major = entry.fetch('major')
      minor = entry.fetch('minor')
      unless major.is_a?(Integer) && major.positive? && minor.is_a?(Integer) && minor >= 0
        raise ArgumentError, 'Invalid major/minor in upstream upgrade path'
      end
      [major, minor]
    end.uniq.sort
    from_minor = current.first(2)
    to_minor = target.first(2)
    raise ArgumentError, 'Source version predates the available upstream upgrade path' if (from_minor <=> stops.first).negative?

    intermediate = stops.select { |stop| (stop <=> from_minor).positive? && (stop <=> to_minor).negative? }
    {
      'from' => current.join('.'),
      'to' => target.join('.'),
      'kind' => if current == target
                  'same_version_rebuild'
                elsif intermediate.empty?
                  'direct_path_candidate'
                else
                  'intermediate_stops_required'
                end,
      'required_intermediate_minors' => intermediate.map { |stop| stop.join('.') + '.x' },
      'check_latest_patch_at_start' => from_minor != to_minor && stops.include?(from_minor),
      'check_latest_patch_at_target' => stops.include?(to_minor),
      'migration_authorized' => false,
      'notes' => [
        'Advisory only. Conditional stops are included conservatively.',
        'Use the latest available patch at every required minor and check official version-specific notes.',
        'Verify database compatibility, background migrations, and backup/restore before any upgrade.',
        'No server files or databases are changed by this command.'
      ]
    }
  end
end

if $PROGRAM_NAME == __FILE__
  begin
    raise ArgumentError, 'Usage: ruby macos/upgrade_plan.rb INSTALLED_VERSION' unless ARGV.length == 1

    root = File.expand_path('..', __dir__)
    target = JSON.parse(File.read(File.join(root, 'macos', 'upstream.json'))).fetch('version')
    stops = YAML.safe_load(File.read(File.join(root, 'macos', 'upstream_upgrade_path.yml')))
    puts JSON.pretty_generate(NativeUpgradePlan.plan(ARGV.fetch(0), target, stops))
  rescue ArgumentError, KeyError, TypeError, Psych::Exception, SystemCallError => error
    warn "ERROR: #{error.message}"
    exit 1
  end
end
