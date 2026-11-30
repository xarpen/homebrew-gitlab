# frozen_string_literal: true

require 'minitest/autorun'
require_relative '../upgrade_plan'

class UpgradePlanTest < Minitest::Test
  STOPS = [
    { 'major' => 18, 'minor' => 11 },
    { 'major' => 19, 'minor' => 2 },
    { 'major' => 19, 'minor' => 5, 'comments' => 'Conditional stop' },
    { 'major' => 19, 'minor' => 8 }
  ].freeze

  def plan(from, to, stops = STOPS)
    NativeUpgradePlan.plan(from, to, stops)
  end

  def test_intermediate_stops_across_major
    result = plan('18.11.2', '19.6.2')
    assert_equal 'intermediate_stops_required', result['kind']
    assert_equal %w[19.2.x 19.5.x], result['required_intermediate_minors']
    assert result['check_latest_patch_at_start']
    refute result['migration_authorized']
  end

  def test_patch_and_same_version
    result = plan('19.5.1', '19.5.9')
    assert_equal 'direct_path_candidate', result['kind']
    assert_empty result['required_intermediate_minors']
    assert result['check_latest_patch_at_target']
    assert_equal 'same_version_rebuild', plan('v19.6.2', '19.6.2')['kind']
  end

  def test_reject_downgrade_and_unstable_versions
    assert_raises(ArgumentError) { plan('19.7.0', '19.6.2') }
    assert_raises(ArgumentError) { plan('19.6.2-rc1', '19.6.2') }
    assert_raises(ArgumentError) { plan('19.06.2', '19.6.2') }
  end

  def test_numeric_order_and_no_duplicate_stops
    result = plan('18.11.2', '19.10.0', STOPS.reverse + STOPS)
    assert_equal %w[19.2.x 19.5.x 19.8.x], result['required_intermediate_minors']
  end

  def test_invalid_upstream_data
    assert_raises(ArgumentError) { plan('18.11.2', '19.6.2', []) }
    assert_raises(ArgumentError) { plan('18.11.2', '19.6.2', [{ 'major' => '19', 'minor' => 2 }]) }
    assert_raises(ArgumentError) { plan('18.10.0', '19.6.2') }
  end
end
