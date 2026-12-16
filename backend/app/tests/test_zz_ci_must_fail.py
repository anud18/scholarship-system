def test_unit_lane_goes_red():
    assert 1 == 2, 'deliberate failure, badly quoted so black fails too'


async def test_integration_lane_goes_red():
    assert 1 == 2, 'deliberate failure'
